import http from '@/api';
import { ADMIN_MODULE } from '@/api/helper/prefix';
import type { IPage } from '@/api/types';
import type {
  ShopOrderCustomizationApproveDTO,
  ShopOrderCustomizationCompleteDTO,
  ShopOrderCustomizationQuery,
  ShopOrderCustomizationRejectDTO,
  ShopOrderCustomizationReworkDTO,
  ShopOrderCustomizationRow,
  ShopOrderCustomizationShipKeycapsDTO,
  ShopOrderCustomizationUpdateFactoryDTO
} from '@/api/types/shop_system/shopOrderCustomization';

export const getShopOrderCustomizationListApi = (params: ShopOrderCustomizationQuery) => {
  return http.get<IPage<ShopOrderCustomizationRow>>(ADMIN_MODULE + `/server/shopOrderCustomization`, params);
};

export const getShopOrderCustomizationDetailApi = (id: number) => {
  return http.get<ShopOrderCustomizationRow>(ADMIN_MODULE + `/server/shopOrderCustomization/${id}`);
};

export const approveShopOrderCustomizationApi = (id: number, params: ShopOrderCustomizationApproveDTO) => {
  return http.post(ADMIN_MODULE + `/server/shopOrderCustomization/${id}/approve`, params);
};

export const rejectShopOrderCustomizationApi = (id: number, params: ShopOrderCustomizationRejectDTO) => {
  return http.post(ADMIN_MODULE + `/server/shopOrderCustomization/${id}/reject`, params);
};

export const updateShopOrderCustomizationFactoryApi = (id: number, params: ShopOrderCustomizationUpdateFactoryDTO) => {
  return http.put(ADMIN_MODULE + `/server/shopOrderCustomization/${id}/factory`, params);
};

export const shipShopOrderCustomizationKeycapsApi = (id: number, params: ShopOrderCustomizationShipKeycapsDTO) => {
  return http.post(ADMIN_MODULE + `/server/shopOrderCustomization/${id}/ship-keycaps`, params);
};

export const reworkShopOrderCustomizationApi = (id: number, params: ShopOrderCustomizationReworkDTO) => {
  return http.post(ADMIN_MODULE + `/server/shopOrderCustomization/${id}/rework`, params);
};

export const completeShopOrderCustomizationApi = (id: number, params?: ShopOrderCustomizationCompleteDTO) => {
  return http.post(ADMIN_MODULE + `/server/shopOrderCustomization/${id}/complete`, params ?? {});
};
