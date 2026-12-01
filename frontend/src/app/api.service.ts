import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { KetQuaDoc, KetQuaTraCuu } from './models';

/** Gọi các API FastAPI ở backend (cùng origin khi chạy build, qua proxy khi ng serve). */
@Injectable({ providedIn: 'root' })
export class ApiService {
  private readonly http = inject(HttpClient);

  /** Gửi các file PDF đã chọn trong trình duyệt lên server để đọc hồ sơ. */
  docHoSo(files: File[]): Observable<KetQuaDoc> {
    const form = new FormData();
    for (const file of files) {
      form.append('files', file, file.name);
    }
    return this.http.post<KetQuaDoc>('/api/ho-so/tai-len', form);
  }

  traCuuMaDoanhNghiep(maDoanhNghiep: string): Observable<KetQuaTraCuu> {
    return this.http.post<KetQuaTraCuu>('/api/tra-cuu/ma-doanh-nghiep', {
      ma_doanh_nghiep: maDoanhNghiep,
    });
  }

  traCuuTenMien(tenMien: string): Observable<KetQuaTraCuu> {
    return this.http.post<KetQuaTraCuu>('/api/tra-cuu/ten-mien', { ten_mien: tenMien });
  }
}
