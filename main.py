import json
import sys
import threading
import webbrowser
from pathlib import Path

from search_mst import tra_cuu_ma_doanh_nghiep
from search_web import tra_cuu_ten_mien

CONG_MAC_DINH = 8765
DIA_CHI = "127.0.0.1"
THU_MUC_BUILD = Path(__file__).resolve().parent / "frontend" / "dist" / "frontend" / "browser"


def trich_xuat_thong_tin_ho_so(duong_dan: Path) -> dict:
    """Trích xuất thông tin từ một PDF hoặc các PDF trong thư mục hồ sơ."""
    from read_pdf import find_brand_pdf, find_brn_pdf, read_brand_pdf, read_brn_pdf

    if duong_dan.is_dir():
        pdf_brandname = find_brand_pdf(duong_dan)
        pdf_doanh_nghiep = find_brn_pdf(duong_dan)
    else:
        pdf_brandname = pdf_doanh_nghiep = duong_dan

    thong_tin_ho_so = {
        "ten_cong_ty": None,
        "brandname": None,
        "linh_vuc": None,
        "canh_bao": [],
        "trang": None,
        "ma_cong_ty": None,
        "ten_mien": None,
    }

    if pdf_brandname is None:
        thong_tin_ho_so["canh_bao"].append("Không tìm thấy PDF khai báo brandname.")
    else:
        thong_tin_ho_so.update(read_brand_pdf(pdf_brandname))

    if pdf_doanh_nghiep is None:
        thong_tin_ho_so["canh_bao"].append("Không tìm thấy PDF chứa mã doanh nghiệp.")
    else:
        thong_tin_ho_so.update(read_brn_pdf(pdf_doanh_nghiep))

    return thong_tin_ho_so


def _mo_trinh_duyet(url: str) -> None:
    webbrowser.open(url)


def chay_giao_dien(cong: int = CONG_MAC_DINH, mo_trinh_duyet: bool = True) -> None:
    """Khởi động API + giao diện Angular trên máy cục bộ."""
    import uvicorn

    from api_server import app

    if not THU_MUC_BUILD.is_dir():
        print(
            "Chưa có giao diện Angular đã build. Chạy:\n"
            "  cd frontend && npm install && npm run build",
            file=sys.stderr,
        )
        return

    url = f"http://{DIA_CHI}:{cong}"
    print(f"Ứng dụng đang chạy tại {url}  (Ctrl+C để thoát)")
    if mo_trinh_duyet:
        threading.Timer(1.5, _mo_trinh_duyet, args=(url,)).start()
    uvicorn.run(app, host=DIA_CHI, port=cong, log_level="warning")


def chay_cli() -> int:
    """Menu dòng lệnh cũ, giữ lại để dùng khi cần: python main.py --cli"""
    def nhap_duong_dan() -> Path:
        while True:
            gia_tri = input("Nhập đường dẫn PDF hoặc thư mục hồ sơ: ").strip().strip('"').strip()
            if not gia_tri:
                print("Bạn chưa nhập đường dẫn.", file=sys.stderr)
                continue
            duong_dan = Path(gia_tri).expanduser()
            if duong_dan.is_dir() or (duong_dan.is_file() and duong_dan.suffix.lower() == ".pdf"):
                return duong_dan
            print(f"Không tìm thấy file PDF hoặc thư mục hợp lệ: {duong_dan}", file=sys.stderr)

    try:
        duong_dan = nhap_duong_dan()
        ho_so = trich_xuat_thong_tin_ho_so(duong_dan)
        print(json.dumps(ho_so, ensure_ascii=False, indent=2))
        while True:
            lua_chon = input("\n1. Tra cứu mã doanh nghiệp\n2. Tra cứu tên miền WHOIS\n0. Thoát\nChọn 1, 2 hoặc 0: ").strip()
            if lua_chon == "0":
                return 0
            if lua_chon == "1":
                ma = ho_so.get("ma_cong_ty")
                if not ma:
                    print("Không đọc được mã doanh nghiệp từ PDF.")
                    continue
                ok = tra_cuu_ma_doanh_nghiep(ma)
            elif lua_chon == "2":
                ten_mien = ho_so.get("ten_mien") or ""
                if not ten_mien:
                    print("Không đọc được tên miền từ PDF.")
                    continue
                ok = tra_cuu_ten_mien(ten_mien)
            else:
                print("Vui lòng nhập 1, 2 hoặc 0.")
                continue
            if not ok:
                print("Không thể hoàn tất thao tác tra cứu.", file=sys.stderr)
    except ModuleNotFoundError as exc:
        print(f"Python đang thiếu thư viện {exc.name}. Hãy dùng môi trường OCR của dự án.", file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        print()
        return 1


def main() -> int:
    """Mặc định mở giao diện web (Angular) trong trình duyệt; --cli để dùng menu dòng lệnh."""
    if "--cli" in sys.argv[1:]:
        return chay_cli()
    try:
        chay_giao_dien()
    except KeyboardInterrupt:
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
