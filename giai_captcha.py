"""Giải reCAPTCHA v2 dạng "chọn tất cả ô có <vật thể>" bằng Gemini.

Chuyển từ project ai-captcha-bypass (Selenium + Firefox) sang Playwright + Chrome:
1. Chụp dòng hướng dẫn, hỏi Gemini vật thể cần chọn.
2. Chụp cả bảng ảnh (đánh số từng ô), hỏi Gemini một lần xem ô nào có vật thể đó.
3. Click các ô đúng, bấm Verify, lặp lại nếu Google đưa thử thách mới.

Cấu hình trong file .env cạnh file này:
    GOOGLE_API_KEY=...            (bắt buộc)
    GEMINI_MODEL=gemini-3.8-flash (tuỳ chọn)
    GEMINI_FALLBACK_MODELS=...    (tuỳ chọn, phân tách bằng dấu phẩy)
    GEMINI_TIMEOUT_GIAY=15        (tuỳ chọn, giới hạn mỗi lần gọi)
"""

import io
import os
import random
import re
import threading
import time
from pathlib import Path

from playwright.sync_api import Error, Frame, Page

try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent / ".env")
except ModuleNotFoundError:
    pass

MODEL_MAC_DINH = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
MODEL_DU_PHONG = [
    m.strip()
    for m in os.getenv(
        "GEMINI_FALLBACK_MODELS",
        "gemini-3.8-flash,gemini-3.7-flash,gemini-3.6-flash,gemini-3.5-flash,gemini-3.5-flash-lite",
    ).split(",")
    if m.strip()
]
# Bảng ảnh reCAPTCHA hết hạn sau ~2 phút, nên không ngồi chờ model quá tải:
# mỗi lần gọi tối đa vài giây, lỗi thì chuyển ngay model khác.
THOI_GIAN_TOI_DA_MOI_LAN_GOI = int(os.getenv("GEMINI_TIMEOUT_GIAY", "15"))
THOI_GIAN_GAC_MODEL_LOI = 300  # giây tạm bỏ qua model vừa quá tải
MA_LOI_CHUYEN_MODEL = {404, 429, 500, 503, 504}
SO_LAN_THU_TOI_DA = 20

_gemini_client = None
_khoa_model = threading.Lock()
_model_tot = None  # model trả lời được gần nhất, thử trước tiên
_model_bi_gac: dict[str, float] = {}  # model -> thời điểm hết bị gác


# --- Gemini ---------------------------------------------------------------


def _client():
    global _gemini_client
    if _gemini_client is None:
        if not os.getenv("GOOGLE_API_KEY"):
            raise RuntimeError("Chưa cấu hình GOOGLE_API_KEY trong file .env.")
        from google import genai
        from google.genai import types

        _gemini_client = genai.Client(
            http_options=types.HttpOptions(timeout=THOI_GIAN_TOI_DA_MOI_LAN_GOI * 1000)
        )
    return _gemini_client


def _thu_tu_model() -> list[str]:
    """Model tốt gần nhất trước, rồi theo danh sách; model đang bị gác xếp cuối."""
    tat_ca = [MODEL_MAC_DINH] + [m for m in MODEL_DU_PHONG if m != MODEL_MAC_DINH]
    with _khoa_model:
        if _model_tot in tat_ca:
            tat_ca.remove(_model_tot)
            tat_ca.insert(0, _model_tot)
        bay_gio = time.monotonic()
        san_sang = [m for m in tat_ca if _model_bi_gac.get(m, 0) <= bay_gio]
        bi_gac = [m for m in tat_ca if m not in san_sang]
    return san_sang + bi_gac


def _danh_dau(model: str, tot: bool) -> None:
    global _model_tot
    with _khoa_model:
        if tot:
            _model_tot = model
            _model_bi_gac.pop(model, None)
        else:
            _model_bi_gac[model] = time.monotonic() + THOI_GIAN_GAC_MODEL_LOI
            if _model_tot == model:
                _model_tot = None


def _hoi_gemini(anh_png: bytes, cau_hoi: str) -> str:
    """Gửi ảnh + câu hỏi tới Gemini; model quá tải/hết giờ thì chuyển ngay model khác."""
    import httpx2 as httpx
    from google.genai import errors, types

    noi_dung = [types.Part.from_bytes(data=anh_png, mime_type="image/png"), cau_hoi]
    loi_cuoi: Exception | None = None
    for model in _thu_tu_model():
        bat_dau = time.monotonic()
        try:
            phan_hoi = _client().models.generate_content(model=model, contents=noi_dung)
        except errors.APIError as exc:
            if exc.code not in MA_LOI_CHUYEN_MODEL:
                raise
            loi_cuoi, ly_do = exc, f"lỗi {exc.code}"
        except httpx.TimeoutException as exc:
            loi_cuoi, ly_do = exc, f"quá {THOI_GIAN_TOI_DA_MOI_LAN_GOI}s"
        else:
            _danh_dau(model, tot=True)
            return (phan_hoi.text or "").strip().lower()
        _danh_dau(model, tot=False)
        print(
            f"[gemini] {model} {ly_do} sau {time.monotonic() - bat_dau:.1f}s, chuyển model khác...",
            flush=True,
        )
    raise loi_cuoi or RuntimeError("Không có model Gemini nào trả lời.")


def hoi_vat_the_can_chon(anh_huong_dan: bytes) -> str:
    return _hoi_gemini(
        anh_huong_dan,
        "Analyze the blue instruction bar in the image. Identify the primary object "
        "the user is asked to select. For example, if it says 'Select all squares "
        "with motorcycles', the object is 'motorcycles'. Respond with only the single "
        "object name in lowercase. If the instruction is to 'click skip', return 'skip'.",
    )


def chon_o_co_vat_the(anh_bang: bytes, vat_the: str, so_o: int, so_cot: int) -> list[int]:
    """Một lần gọi cho cả bảng (gói miễn phí chỉ ~15 lần gọi/phút mỗi model)."""
    so_hang = max(1, so_o // so_cot)
    tra_loi = _hoi_gemini(
        anh_bang,
        f"This image is a {so_hang}x{so_cot} grid of photo tiles from a CAPTCHA. Each tile is "
        f"labeled with a red number in its top-left corner, from 0 to {so_o - 1}, row by row. "
        f"Which tiles contain a '{vat_the}' or any recognizable part of a '{vat_the}'? "
        "Respond with only a JSON array of the tile numbers, for example [1, 4, 7]. "
        "Respond [] if no tile contains it.",
    )
    return sorted({int(x) for x in re.findall(r"\d+", tra_loi) if int(x) < so_o})


def _danh_so_o(anh_bang: bytes, hop_bang: dict, hop_cac_o: list[dict]) -> bytes:
    """Vẽ số thứ tự lên góc từng ô để Gemini trả lời theo số."""
    from PIL import Image, ImageDraw, ImageFont

    anh = Image.open(io.BytesIO(anh_bang)).convert("RGB")
    ti_le = anh.width / hop_bang["width"]
    ve = ImageDraw.Draw(anh)
    co_chu = max(14, int(min(h["width"] for h in hop_cac_o) * ti_le / 5))
    try:
        font = ImageFont.load_default(size=co_chu)
    except TypeError:
        font = ImageFont.load_default()
    for i, h in enumerate(hop_cac_o):
        x = (h["x"] - hop_bang["x"]) * ti_le + 3
        y = (h["y"] - hop_bang["y"]) * ti_le + 3
        ve.rectangle([x, y, x + co_chu * 1.3, y + co_chu * 1.2], fill="white")
        ve.text((x + 2, y), str(i), fill="red", font=font)
    ra = io.BytesIO()
    anh.save(ra, "PNG")
    return ra.getvalue()


# --- Playwright -----------------------------------------------------------


def _tim_frame(page: Page, doan_url: str) -> Frame | None:
    """Tìm frame reCAPTCHA (api2 hoặc enterprise) đang hiển thị trên trang."""
    for frame in page.frames:
        if "recaptcha" not in frame.url or doan_url not in frame.url:
            continue
        try:
            phan_tu = frame.frame_element()
            if phan_tu.is_visible() and (phan_tu.bounding_box() or {}).get("height", 0) > 50:
                return frame
        except Error:
            continue
    return None


def _da_qua_captcha(page: Page) -> bool:
    for frame in page.frames:
        if "recaptcha" in frame.url and "/anchor" in frame.url:
            try:
                if frame.locator("#recaptcha-anchor").get_attribute("aria-checked", timeout=1000) == "true":
                    return True
            except Error:
                pass
    return False


def da_xac_thuc(page: Page) -> bool:
    """Ô 'I'm not a robot' đã được tick (do bộ giải hoặc người dùng)."""
    return _da_qua_captcha(page)


def co_captcha(page: Page) -> bool:
    """Trang có ô 'Tôi không phải người máy' chưa tick hoặc đang mở bảng chọn ảnh."""
    if _tim_frame(page, "/bframe"):
        return True
    return any(_la_o_tick(f) for f in page.frames) and not _da_qua_captcha(page)


def _la_o_tick(frame: Frame) -> bool:
    """Frame ô 'I'm not a robot' (bỏ qua reCAPTCHA ẩn, không có ô để tick)."""
    return "recaptcha" in frame.url and "/anchor" in frame.url and "size=invisible" not in frame.url


def _bam_o_xac_nhan(page: Page) -> None:
    for frame in page.frames:
        if _la_o_tick(frame):
            try:
                frame.locator(".recaptcha-checkbox-border").click(timeout=5000)
                print("Đã tick ô reCAPTCHA.", flush=True)
                return
            except Error:
                pass


O_ANH = "table[class*='rc-imageselect-table'] td"  # lớp thật: rc-imageselect-table-33 / -44


def _doc_vat_the(bframe: Frame) -> tuple[str, bool]:
    """Lấy tên vật thể cần chọn và cho biết bảng có thay ảnh mới sau mỗi lần click không."""
    huong_dan = bframe.locator(".rc-imageselect-instructions")
    huong_dan.wait_for(state="visible", timeout=10_000)
    chu = huong_dan.inner_text().lower()
    thay_anh_moi = "none left" in chu or "không còn" in chu
    vat_the = ""
    dam = huong_dan.locator("strong")
    if dam.count():
        vat_the = dam.first.inner_text().strip().lower()
    if not vat_the:  # không đọc được chữ thì nhờ Gemini đọc ảnh
        vat_the = hoi_vat_the_can_chon(huong_dan.screenshot())
    return vat_the, thay_anh_moi


def _giai_mot_luot(bframe: Frame) -> tuple[str, bool, int]:
    """Chấm và click các ô của bảng hiện tại. Trả về (vật thể, bảng thay ảnh mới?, số ô đã click)."""
    vat_the, thay_anh_moi = _doc_vat_the(bframe)
    print(f"Cần chọn '{vat_the}'" + (" (ảnh được thay mới sau mỗi lần click)" if thay_anh_moi else ""), flush=True)
    if vat_the == "skip":
        return vat_the, False, 0

    bang = bframe.locator("table[class*='rc-imageselect-table']")
    cac_o = bframe.locator(O_ANH)
    so_o = cac_o.count()
    if so_o == 0:
        raise Error("Không tìm thấy ô ảnh nào trong bảng reCAPTCHA.")
    so_cot = bang.locator("tr").first.locator("td").count() or 3
    hop_bang = bang.bounding_box()
    hop_cac_o = [cac_o.nth(i).bounding_box() for i in range(so_o)]
    anh_bang = _danh_so_o(bang.screenshot(), hop_bang, hop_cac_o)
    try:
        can_click = chon_o_co_vat_the(anh_bang, vat_the, so_o, so_cot)
    except Exception as exc:
        print(f"Lỗi khi hỏi Gemini: {exc}", flush=True)
        can_click = []
    print(f"Gemini chấm {so_o} ô → click {can_click}", flush=True)
    for i in can_click:
        try:
            cac_o.nth(i).click(timeout=3000)
            time.sleep(random.uniform(0.2, 0.5))
        except Error as exc:
            print(f"Không click được ô {i}: {exc}", flush=True)
    return vat_the, thay_anh_moi, len(can_click)


def giai_recaptcha(page: Page) -> bool:
    """Giải reCAPTCHA v2 trên trang. Trả về True nếu đã qua (hoặc không có captcha)."""
    if not co_captcha(page):
        return True

    print("Phát hiện reCAPTCHA, đang giải bằng Gemini...", flush=True)
    if not _tim_frame(page, "/bframe"):
        _bam_o_xac_nhan(page)
        page.wait_for_timeout(2000)

    for lan in range(1, SO_LAN_THU_TOI_DA + 1):
        if _da_qua_captcha(page):
            break
        bframe = _tim_frame(page, "/bframe")
        if bframe is None:
            break
        print(f"Lượt giải {lan}/{SO_LAN_THU_TOI_DA}...", flush=True)
        try:
            _, thay_anh_moi, so_click = _giai_mot_luot(bframe)
            if thay_anh_moi and so_click:
                # Ảnh mới mờ dần hiện ra ở các ô vừa click: chờ rồi chấm lại, chưa bấm Verify.
                page.wait_for_timeout(4500)
                continue
            # Nút có thể là Verify / Next / Skip, cùng id.
            bframe.locator("#recaptcha-verify-button").click(timeout=5000)
        except Error as exc:
            print(f"Lỗi khi thao tác bảng ảnh: {exc}", flush=True)
        page.wait_for_timeout(2500)

    if _da_qua_captcha(page) or not co_captcha(page):
        print("Đã giải xong reCAPTCHA.", flush=True)
        return True
    print("Chưa giải được reCAPTCHA, hãy giải tay trên Chrome.", flush=True)
    return False


def giai_neu_co(page: Page) -> bool:
    """Gọi ở các bước của luồng tra cứu; bỏ qua nhanh khi không có captcha hoặc chưa cấu hình key."""
    try:
        if not co_captcha(page):
            return True
        if not os.getenv("GOOGLE_API_KEY"):
            print("Có reCAPTCHA nhưng chưa cấu hình GOOGLE_API_KEY, hãy giải tay.", flush=True)
            return False
        return giai_recaptcha(page)
    except Error as exc:
        print(f"Bỏ qua bước giải captcha: {exc}", flush=True)
        return False
