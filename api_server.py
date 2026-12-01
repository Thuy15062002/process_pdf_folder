"""Backend FastAPI: cung cấp API cho giao diện Angular và phục vụ file build của Angular.

Chạy trực tiếp qua main.py. API chạy trên máy cục bộ (127.0.0.1).
File hồ sơ được chọn trong trình duyệt rồi gửi lên đây; không dùng hộp thoại của server.
"""

import contextlib
import io
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from fastapi import File, HTTPException, UploadFile
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from main import trich_xuat_thong_tin_ho_so
from search_mst import tra_cuu_ma_doanh_nghiep
from search_web import tra_cuu_ten_mien

THU_MUC_GOC = Path(__file__).resolve().parent
THU_MUC_BUILD_ANGULAR = THU_MUC_GOC / "frontend" / "dist" / "frontend" / "browser"

# OCR và Chrome đều nặng và không nên chạy song song.
khoa_xu_ly = threading.Lock()

app = FastAPI(title="Xử lý hồ sơ PDF")


class YeuCauMaDoanhNghiep(BaseModel):
    ma_doanh_nghiep: str


class YeuCauTenMien(BaseModel):
    ten_mien: str


class KetQuaTraCuu(BaseModel):
    thanh_cong: bool
    nhat_ky: list[str]


class _GhiKep(io.StringIO):
    """Vừa lưu nhật ký để trả về giao diện, vừa in ngay ra cửa sổ server."""

    def write(self, s: str) -> int:
        sys.__stdout__.write(s)
        sys.__stdout__.flush()
        return super().write(s)


def _chay_co_nhat_ky(ham):
    """Chạy hàm và thu lại nội dung print() để hiển thị trên giao diện."""
    bo_dem = _GhiKep()
    with contextlib.redirect_stdout(bo_dem):
        ket_qua = ham()
    nhat_ky = [dong.strip() for dong in bo_dem.getvalue().splitlines() if dong.strip()]
    return ket_qua, nhat_ky


@app.get("/api/health")
def kiem_tra_suc_khoe() -> dict:
    return {"trang_thai": "ok"}


DUOI_HO_TRO = (".pdf", ".rar")


def _giai_nen_rar(file_rar: Path, noi_den: Path) -> None:
    """Giải nén file RAR vào noi_den. Ưu tiên unar, không có thì dùng bsdtar (có sẵn trên macOS)."""
    noi_den.mkdir(parents=True, exist_ok=True)
    cong_cu = shutil.which("unar")
    if cong_cu:
        lenh = [cong_cu, "-q", "-f", "-o", str(noi_den), str(file_rar)]
    else:
        bsdtar = shutil.which("bsdtar")
        if not bsdtar:
            raise HTTPException(
                status_code=500,
                detail="Máy chưa có công cụ giải nén RAR. Cài bằng: brew install unar",
            )
        lenh = [bsdtar, "-xf", str(file_rar), "-C", str(noi_den)]

    # stdin=DEVNULL: RAR có mật khẩu sẽ báo lỗi thay vì treo chờ nhập.
    ket_qua = subprocess.run(
        lenh,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    if ket_qua.returncode != 0:
        chi_tiet = (ket_qua.stderr or ket_qua.stdout).strip()[-200:] or "lỗi không rõ"
        raise HTTPException(
            status_code=400,
            detail=f"Không giải nén được file {file_rar.name} (có thể có mật khẩu hoặc file hỏng): {chi_tiet}",
        )


def _gom_pdf_tu_thu_muc(thu_muc: Path, noi_den: Path) -> list[Path]:
    """Lấy mọi file PDF (kể cả trong thư mục con đã giải nén) và chép phẳng vào noi_den."""
    ket_qua: list[Path] = []
    for nguon in sorted(thu_muc.rglob("*")):
        if nguon.is_symlink() or not nguon.is_file() or nguon.suffix.lower() != ".pdf":
            continue
        dich = noi_den / f"{len(ket_qua)}_{nguon.name}"
        shutil.copyfile(nguon, dich)
        ket_qua.append(dich)
    return ket_qua


@app.post("/api/ho-so/tai-len")
def doc_ho_so_tai_len(files: list[UploadFile] = File(...)) -> dict:
    """Nhận file PDF hoặc RAR do người dùng chọn, giải nén RAR nếu cần, rồi đọc hồ sơ."""
    hop_le = [f for f in files if (f.filename or "").lower().endswith(DUOI_HO_TRO)]
    if not hop_le:
        raise HTTPException(status_code=400, detail="Chưa chọn file PDF hoặc RAR nào.")

    thu_muc_tam = Path(tempfile.mkdtemp(prefix="ho_so_"))
    try:
        thu_muc_pdf = thu_muc_tam / "pdf"
        thu_muc_pdf.mkdir()

        for i, f in enumerate(hop_le):
            ten = Path(f.filename or f"file_{i}").name  # bỏ mọi thư mục cha
            if ten.lower().endswith(".pdf"):
                dich = thu_muc_pdf / f"up_{i}_{ten}"
                with dich.open("wb") as dau_ra:
                    shutil.copyfileobj(f.file, dau_ra)
            else:  # .rar
                file_rar = thu_muc_tam / f"up_{i}_{ten}"
                with file_rar.open("wb") as dau_ra:
                    shutil.copyfileobj(f.file, dau_ra)
                noi_giai_nen = thu_muc_tam / f"giai_nen_{i}"
                _giai_nen_rar(file_rar, noi_giai_nen)
                _gom_pdf_tu_thu_muc(noi_giai_nen, thu_muc_pdf)

        pdf = sorted(thu_muc_pdf.glob("*.pdf"))
        if not pdf:
            raise HTTPException(status_code=400, detail="Không tìm thấy file PDF nào trong lựa chọn.")

        # Một PDF: đọc đúng file đó. Nhiều PDF (thư mục hoặc RAR): đọc cả thư mục như chế độ thư mục.
        nguon = pdf[0] if len(pdf) == 1 else thu_muc_pdf

        with khoa_xu_ly:
            ho_so, nhat_ky = _chay_co_nhat_ky(lambda: trich_xuat_thong_tin_ho_so(nguon))
        return {"ho_so": ho_so, "nhat_ky": nhat_ky}
    finally:
        shutil.rmtree(thu_muc_tam, ignore_errors=True)


@app.post("/api/tra-cuu/ma-doanh-nghiep", response_model=KetQuaTraCuu)
def tra_cuu_mst(yeu_cau: YeuCauMaDoanhNghiep) -> KetQuaTraCuu:
    ma = yeu_cau.ma_doanh_nghiep.strip()
    if not ma:
        raise HTTPException(status_code=400, detail="Mã doanh nghiệp không được để trống.")

    with khoa_xu_ly:
        thanh_cong, nhat_ky = _chay_co_nhat_ky(lambda: tra_cuu_ma_doanh_nghiep(ma))
    return KetQuaTraCuu(thanh_cong=bool(thanh_cong), nhat_ky=nhat_ky)


@app.post("/api/tra-cuu/ten-mien", response_model=KetQuaTraCuu)
def tra_cuu_web(yeu_cau: YeuCauTenMien) -> KetQuaTraCuu:
    ten_mien = yeu_cau.ten_mien.strip()
    if not ten_mien:
        raise HTTPException(status_code=400, detail="Tên miền không được để trống.")

    with khoa_xu_ly:
        thanh_cong, nhat_ky = _chay_co_nhat_ky(lambda: tra_cuu_ten_mien(ten_mien))
    return KetQuaTraCuu(thanh_cong=bool(thanh_cong), nhat_ky=nhat_ky)


# Phục vụ giao diện Angular đã build. Đặt cuối cùng để không che các route /api.
if THU_MUC_BUILD_ANGULAR.is_dir():
    app.mount(
        "/",
        StaticFiles(directory=THU_MUC_BUILD_ANGULAR, html=True),
        name="giao-dien",
    )
