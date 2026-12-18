"""Nhóm bất động sản (owner 2026-12-01; L1 BĐS v1.0 trong thư viện v2.7.2): family con của phi tài chính.

Dùng lại danh mục dòng, mã nguồn, method và engine cân vay của phi tài chính; chỉ khác template L1
(config/templates/real_estate): doanh thu theo tín hiệu tiền trả trước / tồn kho / hồi về trung bình, biên gộp bình
quân theo trọng số doanh thu, lãi suất quý bỏ quan sát cũ. Một mô hình cho mọi DN ngành BĐS (phát triển dự án, KCN /
cho thuê; owner 2026-12-02). Spec: docs/L1_bat_dong_san.md.
"""

from __future__ import annotations

from quick_model.engine.validation import Issue
from quick_model.families.base import FAMILIES_DIR
from quick_model.families.nonfinancial import NonFinancialFamily
from quick_model.families.nonfinancial.engine import NonFinancialEngine
from quick_model.families.real_estate import defaults as _defaults  # noqa: F401  (đăng ký stat default năm)
from quick_model.families.real_estate import revenue as _revenue  # noqa: F401  (đăng ký cách dựng doanh thu quý)
from quick_model.families.real_estate.classify import GROUP_LABELS, classify
from quick_model.families.real_estate.metrics import RealEstateMetrics
from quick_model.families.real_estate.revenue import signal_names


class RealEstateEngine(NonFinancialEngine):
    def run(self, h, scenario, defaults):
        r = super().run(h, scenario, defaults)
        c = classify(h)  # chỉ để công bố; mô hình như nhau cho mọi nhóm
        r.issues.append(Issue("info", "RE-CLS-01", "revenue", None, None,
                              f"Nhóm BĐS theo cấu trúc tài sản: {GROUP_LABELS[c['group']]} ({c['note']})."))
        return r


class RealEstateFamily(NonFinancialFamily):
    family_id = "real_estate"
    label_vn = "Bất động sản"
    data_family = "nonfinancial"  # cùng bảng GBQ, manifest, danh mục dòng

    @property
    def config_dir(self):
        return FAMILIES_DIR / self.data_family

    def engine(self, template, bs_lines=None) -> RealEstateEngine:
        problems = self.validate_template(template)
        if problems:
            raise ValueError(f"Template {template.template_id} không chạy được với nhóm {self.label_vn}: "
                             + "; ".join(problems))
        return RealEstateEngine(self, template, bs_lines)

    def metrics(self, history, origin: str, annual: bool, adjustments: dict | None = None) -> RealEstateMetrics:
        return RealEstateMetrics(history, origin, annual, adjustments)

    def validate_template(self, template) -> list[str]:
        problems = super().validate_template(template)
        names = {n[2:] for n in dir(RealEstateMetrics) if n.startswith("m_")}
        # lớp cha kiểm metric theo NonFinancialMetrics: bỏ lỗi của metric riêng BĐS, kiểm lại theo RealEstateMetrics
        problems = [p for p in problems if not any(f"{n!r}" in p for n in names)]
        for aid, d in template.default_specs.items():
            for m in (signal_names(d) if d.get("stat") == "signal_growth" else []):
                if m not in names:
                    problems.append(f"{aid}: tín hiệu không có {m!r}")
        return problems
