"""Đặt cây nguồn đã kiểm cạnh lớp nối bên trong wheel."""

from pathlib import Path
import shutil
from setuptools import setup
from setuptools.command.build_py import build_py


class Build(build_py):
    def run(self):
        super().run()
        src = Path(__file__).resolve().parents[1] / "he_thong"
        data = src.parent / "doi-chieu/dashboard"
        if data.is_dir():
            shutil.copytree(
                data,
                Path(self.build_lib) / "acbs_dinh_gia/dashboard",
                dirs_exist_ok=True,
            )
        dest = Path(self.build_lib) / "acbs_dinh_gia/he_thong"
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(
            src, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
        )


setup(cmdclass={"build_py": Build})
