export interface HoSo {
  ten_cong_ty: string | null;
  brandname: string | null;
  linh_vuc: unknown;
  canh_bao: string[];
  trang: unknown;
  ma_cong_ty: string | null;
  ten_mien: string | null;
}

export interface KetQuaDoc {
  ho_so: HoSo;
  nhat_ky: string[];
}

export interface KetQuaTraCuu {
  thanh_cong: boolean;
  nhat_ky: string[];
}
