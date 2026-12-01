import { HttpErrorResponse } from '@angular/common/http';
import { Component, computed, inject, signal } from '@angular/core';
import { Observable } from 'rxjs';
import { finalize } from 'rxjs/operators';

import { ApiService } from './api.service';
import { HoSo, KetQuaDoc, KetQuaTraCuu } from './models';

interface ThongBao {
  loai: 'loi' | 'thanh-cong' | 'thong-tin';
  noiDung: string;
}

@Component({
  selector: 'app-root',
  templateUrl: './app.html',
  styleUrl: './app.css',
})
export class App {
  private readonly api = inject(ApiService);

  protected readonly fileDaChon = signal<File[]>([]);
  protected readonly hoSo = signal<HoSo | null>(null);
  protected readonly nhatKy = signal<string[]>([]);
  protected readonly dangXuLy = signal<string | null>(null);
  protected readonly thongBao = signal<ThongBao | null>(null);

  protected readonly coHoSo = computed(() => this.hoSo() !== null);
  protected readonly coCanhBao = computed(() => (this.hoSo()?.canh_bao.length ?? 0) > 0);
  protected readonly tenFileDaChon = computed(() =>
    this.fileDaChon()
      .map((f) => f.name)
      .join(', '),
  );

  /** Nhận file từ hộp chọn file/thư mục của trình duyệt (popup do trình duyệt mở, luôn hiện trước). */
  protected chonFile(event: Event): void {
    const input = event.target as HTMLInputElement;
    const hopLe = Array.from(input.files ?? []).filter((f) => /\.(pdf|rar)$/i.test(f.name));
    input.value = ''; // cho phép chọn lại đúng file đó lần sau
    if (hopLe.length === 0) {
      this.thongBao.set({ loai: 'thong-tin', noiDung: 'Không có file PDF hoặc RAR nào trong lựa chọn.' });
      return;
    }
    this.fileDaChon.set(hopLe);
    this.hoSo.set(null);
    this.thongBao.set(null);
  }

  protected docHoSo(): void {
    const files = this.fileDaChon();
    if (files.length === 0) {
      this.thongBao.set({ loai: 'thong-tin', noiDung: 'Hãy chọn file PDF hoặc thư mục hồ sơ trước.' });
      return;
    }
    this.chay('Đang đọc hồ sơ bằng OCR, vui lòng chờ...', this.api.docHoSo(files), (ketQua: KetQuaDoc) => {
      this.hoSo.set(ketQua.ho_so);
      this.themNhatKy(ketQua.nhat_ky);
      const soCanhBao = ketQua.ho_so.canh_bao.length;
      this.thongBao.set(
        soCanhBao
          ? { loai: 'thong-tin', noiDung: `Đọc xong, có ${soCanhBao} cảnh báo.` }
          : { loai: 'thanh-cong', noiDung: 'Đọc hồ sơ xong.' },
      );
    });
  }

  protected traCuuMaDoanhNghiep(): void {
    const ma = this.hoSo()?.ma_cong_ty;
    if (!ma) {
      this.thongBao.set({ loai: 'loi', noiDung: 'Không đọc được mã doanh nghiệp từ hồ sơ.' });
      return;
    }
    this.chay(
      `Đang tra cứu mã doanh nghiệp ${ma} trên Chrome. Đóng cửa sổ Chrome để kết thúc.`,
      this.api.traCuuMaDoanhNghiep(ma),
      (ketQua: KetQuaTraCuu) => this.xuLyKetQuaTraCuu(ketQua),
    );
  }

  protected traCuuTenMien(): void {
    const tenMien = this.hoSo()?.ten_mien;
    if (!tenMien) {
      this.thongBao.set({ loai: 'loi', noiDung: 'Không đọc được tên miền từ hồ sơ.' });
      return;
    }
    this.chay(
      `Đang tra cứu WHOIS cho ${tenMien} trên Chrome. Đóng cửa sổ Chrome để kết thúc.`,
      this.api.traCuuTenMien(tenMien),
      (ketQua: KetQuaTraCuu) => this.xuLyKetQuaTraCuu(ketQua),
    );
  }

  /** Hiển thị giá trị bất kỳ từ JSON (chuỗi, mảng, số, null) dưới dạng văn bản. */
  protected giaTri(v: unknown): string {
    if (v === null || v === undefined || v === '') return '—';
    if (Array.isArray(v)) return v.length ? v.join(', ') : '—';
    if (typeof v === 'object') return JSON.stringify(v);
    return String(v);
  }

  protected jsonHoSo(): string {
    return JSON.stringify(this.hoSo(), null, 2);
  }

  private xuLyKetQuaTraCuu(ketQua: KetQuaTraCuu): void {
    this.themNhatKy(ketQua.nhat_ky);
    this.thongBao.set(
      ketQua.thanh_cong
        ? { loai: 'thanh-cong', noiDung: 'Tra cứu hoàn tất.' }
        : { loai: 'thong-tin', noiDung: 'Tra cứu chưa hoàn tất, xem nhật ký.' },
    );
  }

  private chay<T>(thongBaoDang: string, nguon: Observable<T>, xuLy: (ketQua: T) => void): void {
    if (this.dangXuLy()) return;
    this.dangXuLy.set(thongBaoDang);
    this.thongBao.set(null);
    nguon.pipe(finalize(() => this.dangXuLy.set(null))).subscribe({
      next: xuLy,
      error: (loi: HttpErrorResponse) => this.hienLoi(loi),
    });
  }

  private hienLoi(loi: HttpErrorResponse): void {
    const chiTiet = typeof loi.error?.detail === 'string' ? loi.error.detail : loi.message;
    this.thongBao.set({ loai: 'loi', noiDung: chiTiet });
  }

  private themNhatKy(dong: string[]): void {
    if (dong.length) this.nhatKy.update((cu) => [...cu, ...dong]);
  }
}
