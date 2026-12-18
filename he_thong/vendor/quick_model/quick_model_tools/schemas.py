"""Định nghĩa ba công cụ cho AI (dạng JSON Schema của Claude API: name, description, input_schema)."""
from . import settings

FORECAST = {
    "name": "quick_model_forecast",
    "description": (
        "Dự phóng báo cáo tài chính của một mã (phi tài chính, bất động sản ICB 8633 và 8637, ngân hàng) bằng mô hình L1. "
        "Chứng khoán, bảo hiểm, ICB 86xx khác bị từ chối FAMILY_UNSUPPORTED (chờ bản cập nhật mô hình); "
        "bất động sản theo khoá ROUTING real_estate_on (mặc định bật). Trả lời ngắn (tỷ đồng). "
        "Dùng số khi usable = true; flags là lưu ý (thiếu vốn, LNST âm...), không chặn; "
        "usable = false thì reasons nói lý do (NEEDS_INPUT: truyền overrides). Không có giá."
    ),
    "input_schema": {"type": "object", "additionalProperties": False, "required": ["op"], "properties": {
        "op": {"enum": ["run", "view", "explain", "assumptions"]},
        "ticker": {"type": "string"},
        "com_type_code": {"type": "string", "description": "run, bắt buộc: COM_TYPE_CODE của dòng ORGANIZATION có STATUS = 1 (CT, NH; CK và BH chưa hỗ trợ)"},
        "icb_code": {"type": "string", "description": "run, bắt buộc: ICB_CODE 4 chữ số của dòng ORGANIZATION (CT với 8633, 8637 là bất động sản: nhóm real_estate khi khoá real_estate_on bật, mặc định bật; 86xx khác chưa hỗ trợ)"},
        "family": {"enum": ["nonfinancial", "real_estate", "bank"], "description": "assumptions: bắt buộc; run: không cần, nếu có phải khớp nhóm suy từ com_type_code"},
        "dataset_dir": {"type": "string", "description": "run: thư mục có <ticker>_is.csv … (cột GBQ)"}, "store": {"type": "string", "description": "thư mục lưu lượt chạy, giữ giữa các lần gọi"},
        "years": {"type": "integer", "minimum": 1, "maximum": 10}, "overrides": {"type": "object", "description": "{mã giả định: số | [số mỗi năm] | {năm: số}}; tỷ lệ là phân số"},
        "rebase": {"type": "boolean", "description": "run: đặt lại giả định khi cổng báo đổi phạm vi hợp nhất; chỉ dùng sau lượt bị SCOPE_SUSPECT hoặc SCOPE_SUSPECT_KEPT"},
        "auto_rebase": {"type": "boolean", "description": "run: nghi đổi phạm vi hợp nhất thì báo SCOPE_SUSPECT (mời chạy lại với rebase) hay SCOPE_SUSPECT_KEPT (giữ giả định của mô hình). Mặc định true, trừ nhóm trong settings.REBASE auto_off"},
        "run_id": {"type": "string"}, "view": {"enum": ["brief", "thesis", "table", "assumptions", "issues", "one_offs", "ratios"]}, "freq": {"enum": ["year", "quarter"]},
        "line": {"type": "string"}, "period": {"type": "string"}}}}

CHOICE = {"type": "object", "additionalProperties": False, "required": ["methods"], "properties": {
    "decided_by": {"type": "string", "description": "vai đã chọn"},
    "methods": {"type": "object", "minProperties": 1, "maxProperties": 3, "propertyNames": {"enum": ["pe", "pb", "pb_roe", "residual_income"]},
                "additionalProperties": {"type": "object", "additionalProperties": False, "required": ["weight", "reason"], "properties": {
                    "weight": {"type": "number", "exclusiveMinimum": 0, "maximum": 1}, "multiple": {"type": "number", "exclusiveMinimum": 0, "description": "pe, pb"},
                    "beta": {"type": "number", "description": "pb_roe, residual_income"}, "g": {"type": "number", "description": "pb_roe, residual_income: tăng trưởng dài hạn"},
                    "reason": {"type": "string", "minLength": 30, "maxLength": 600}}}}}}

VALUATION = {
    "name": "quick_model_valuation",
    "description": "Định giá từ một lượt dự phóng. Gọi không kèm choice: bảng đo (không có giá) để AI chọn phương pháp, tỷ trọng, bội số. Gọi kèm choice: kiểm rồi tính. Không có mặc định nào. Luật tạm thời, chưa phải công thức cuối cùng Phòng Phân tích chốt.",
    "input_schema": {"type": "object", "additionalProperties": False, "required": ["run_id", "store", "valuation_date", "multiples_csv", "shares_million", "shares_source"], "properties": {
        "run_id": {"type": "string"}, "store": {"type": "string"}, "valuation_date": {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"},
        "multiples_csv": {"type": "string", "description": "CSV lịch sử bội số theo ngày: date, pe, pb (ít nhất " + str(settings.VALUATION["min_days"]) + " phiên)"},
        "shares_million": {"type": "number", "exclusiveMinimum": 0}, "shares_source": {"type": "string"},
        "market": {"type": "object", "required": ["rf", "erp"], "properties": {"rf": {"type": "number"}, "erp": {"type": "number"}}, "description": "để dựng chi phí vốn chủ cho pb_roe và residual_income"},
        "eps_deduction": {"type": "number", "description": "phần LNST trích quỹ khen thưởng, phúc lợi"}, "dps": {"type": "number", "description": "cổ tức tiền mặt mỗi năm, đồng/cp"},
        "dividend_events": {"type": "array", "description": "các đợt cổ tức tiền đã có ngày GDKHQ tới ngày định giá (ex: ngày GDKHQ, dps: đồng/cp), để không trừ lại phần cổ tức năm đầu đã nằm trong vốn chủ quý thực tế cuối", "items": {"type": "object", "required": ["ex", "dps"], "properties": {"ex": {"type": "string"}, "dps": {"type": "number"}}}},
        "keep_one_offs": {"type": "boolean"}, "catalysts": {"type": "array", "items": {"type": "object", "required": ["code", "text"], "properties": {"code": {"type": "string"}, "text": {"type": "string"}}}},
        "choice": CHOICE}}}

SCENARIO = {
    "name": "quick_model_scenarios",
    "description": "Ba kịch bản định giá 12 tháng (Xấu, Cơ sở, Tốt) cho Bảng 5 của báo cáo F2, dựng từ lịch sử của chính mã trên mô hình L1: đo độ nhạy LNST công ty mẹ "
                   "với từng giả định (phân vị 25 đến 75), lấy ba giả định nhạy nhất, mỗi năm lịch sử cho một bộ giá trị thật; Xấu và Tốt là năm đứng thứ "
                   "round(0,2 × n) từ dưới lên và từ trên xuống, giữ thứ tự Xấu ≤ Cơ sở ≤ Tốt (năm ngược phía Cơ sở không được nhận; không năm nào đúng phía thì "
                   "kịch bản vắng, lý do ở missing_scenarios). Trả số (tỷ đồng, đồng/cp), table_md, method_md và câu why cho từng kịch bản. Bội số và tỷ trọng "
                   "do người gọi truyền (đúng 1 phương pháp, tỷ trọng 1, như quick_model_valuation), cùng một bội số cho cả ba kịch bản; P/B theo ROE (pb_roe, chỉ basis ntm, cần market) dùng cùng beta, g cho cả "
                   "ba kịch bản và ROE của chính từng kịch bản, như quick_model_valuation; lợi nhuận thặng dư (residual_income, chỉ basis ntm, cần market) dùng cùng "
                   "beta, g và LNST, vốn chủ của chính từng kịch bản, như quick_model_valuation; công cụ không tự chọn. Chứng khoán, bảo hiểm, ICB 86xx ngoài 8633, 8637 bị từ chối FAMILY_UNSUPPORTED. "
                   "Chạy khoảng 30 lượt mô hình. " + settings.SCENARIOS["rule_status"][:1].upper() + settings.SCENARIOS["rule_status"][1:] + ".",
    "input_schema": {"type": "object", "additionalProperties": False, "required": ["ticker", "com_type_code", "icb_code", "dataset_dir"], "properties": {
        "ticker": {"type": "string"},
        "com_type_code": {"type": "string", "description": "COM_TYPE_CODE của dòng ORGANIZATION có STATUS = 1 (CT, NH; CK và BH chưa hỗ trợ)"},
        "icb_code": {"type": "string", "description": "ICB_CODE 4 chữ số của dòng ORGANIZATION (CT với 8633, 8637 là bất động sản: nhóm real_estate khi khoá real_estate_on bật, mặc định bật; 86xx khác chưa hỗ trợ)"},
        "dataset_dir": {"type": "string", "description": "thư mục có <ticker>_is.csv … (cột GBQ)"},
        "years": {"type": "integer", "minimum": settings.SCENARIOS["years"]["min"], "maximum": settings.SCENARIOS["years"]["max"],
                  "description": "số năm dự phóng, mặc định " + str(settings.SCENARIOS["years"]["default"])},
        "base_overrides": {"type": "object", "description": "giả định kịch bản cơ sở đã đặt tay {mã giả định: {năm: số}}; giữ nguyên trong mọi lượt, không được chọn làm biến kịch bản"},
        "shares_million": {"type": "number", "exclusiveMinimum": 0, "description": "số cổ phiếu (triệu): có thì tính EPS, BVPS"},
        "price": {"type": "number", "exclusiveMinimum": 0, "description": "giá hiện tại (đồng/cp): có cùng valuation thì tính upside"},
        "basis": {"enum": list(settings.SCENARIOS["bases"]), "description": "rank_year (mặc định): EPS, BVPS của năm xếp hạng; ntm: EPS, BVPS 12 tháng tới "
                  "từ valuation_date, đúng cách quick_model_valuation tính FA3 (cùng bội số thì Cơ sở trùng FA3)"},
        "valuation_date": {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$", "description": "basis ntm, bắt buộc: ngày định giá như quick_model_valuation"},
        "dps": {"type": "number", "minimum": 0, "description": "basis ntm: cổ tức tiền mặt mỗi năm (đồng/cp), trừ cộng dồn khỏi BVPS như quick_model_valuation"},
        "dividend_events": {"type": "array", "description": "basis ntm: các đợt cổ tức tiền đã có ngày GDKHQ tới ngày định giá, như quick_model_valuation (phần cổ tức năm đầu đã nằm trong vốn chủ không trừ lại)", "items": {"type": "object", "required": ["ex", "dps"], "properties": {"ex": {"type": "string"}, "dps": {"type": "number"}}}},
        "eps_deduction": {"type": "number", "minimum": 0, "exclusiveMaximum": 1, "description": "basis ntm: phần LNST trích quỹ khen thưởng, phúc lợi"},
        "keep_one_offs": {"type": "boolean", "description": "basis ntm: giữ khoản một lần trong EPS (lượt dự phóng REBASED thì truyền true, như quick_model_valuation)"},
        "market": {"type": "object", "required": ["rf", "erp"], "properties": {"rf": {"type": "number"}, "erp": {"type": "number"}},
                   "description": "bắt buộc khi có pb_roe hoặc residual_income: rf, erp (phân số) để dựng chi phí vốn chủ = rf + beta × erp, như quick_model_valuation"},
        "valuation": {"type": "object", "additionalProperties": False, "required": ["methods"], "properties": {
            "methods": {"type": "object", "minProperties": settings.VALUATION["methods_count"][0], "maxProperties": settings.VALUATION["methods_count"][1],
                        "propertyNames": {"enum": list(settings.SCENARIOS["methods"])},
                        "description": "đúng 1 phương pháp (như quick_model_valuation), tỷ trọng 1; pe, pb cần multiple; pb_roe, residual_income cần beta, g (chỉ basis ntm, kèm market)",
                        "additionalProperties": {"type": "object", "additionalProperties": False, "required": ["weight"], "properties": {
                            "weight": {"type": "number", "exclusiveMinimum": 0, "maximum": 1, "description": "1 khi chỉ một phương pháp"},
                            "multiple": {"type": "number", "exclusiveMinimum": 0, "description": "pe, pb"},
                            "beta": {"type": "number", "minimum": float(settings.VALUATION["beta_range"][0]), "maximum": float(settings.VALUATION["beta_range"][1]),
                                     "description": "pb_roe, residual_income"},
                            "g": {"type": "number", "minimum": float(settings.VALUATION["g_range"][0]), "maximum": float(settings.VALUATION["g_range"][1]),
                                  "description": "pb_roe, residual_income: tăng trưởng dài hạn (phân số)"}}}}}}}}}


def tool_definitions() -> list[dict]:
    return [FORECAST, VALUATION, SCENARIO]
