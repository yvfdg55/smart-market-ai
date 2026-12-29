export type Role = "SUPER_ADMIN" | "ADMIN" | "SELLER" | "CUSTOMER" | "SUPPORT" | "AI_AGENT";

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: Role;
  mfa_enabled: boolean;
  phone?: string | null;
}

export interface SessionInfo {
  id: string;
  created_at: string;
  last_seen_at: string;
  expires_at: string;
  ip_address: string | null;
  user_agent: string | null;
  current: boolean;
}

export interface Me {
  user: User;
  capabilities: string[];
  store_id: string | null;
  csrf_token: string;
}

export interface LoginResponse {
  mfa_required: boolean;
  challenge: string | null;
  user: User | null;
  csrf_token: string | null;
  capabilities: string[];
}

export interface Category {
  id: string;
  slug: string;
  name_ar: string;
  name_en: string;
  parent_id: string | null;
  is_active: boolean;
  sort_order: number;
}

export interface Variant {
  id: string;
  name_ar: string;
  name_en: string;
  sku: string | null;
  price_cents: number | null;
  stock_quantity: number;
  is_active: boolean;
}

export interface Product {
  id: string;
  store_id: string;
  category_id: string | null;
  slug: string;
  name_ar: string;
  name_en: string;
  description_ar: string;
  description_en: string;
  price_cents: number;
  currency: string;
  stock_quantity: number;
  status: string;
  variants: Variant[];
  image_ids: string[];
}

export interface ProductPage {
  items: Product[];
  page: number;
  limit: number;
  total: number;
}

export interface CartItem {
  id: string;
  product_id: string;
  variant_id: string | null;
  store_id: string;
  name_ar: string;
  name_en: string;
  unit_price_cents: number;
  quantity: number;
  line_total_cents: number;
  available_stock: number;
}

export interface Cart {
  items: CartItem[];
  subtotal_cents: number;
  currency: string;
}

export interface OrderItem {
  id: string;
  product_id: string | null;
  variant_id: string | null;
  name_ar: string;
  name_en: string;
  unit_price_cents: number;
  quantity: number;
  line_total_cents: number;
}

export interface Suborder {
  id: string;
  store_id: string;
  subtotal_cents: number;
  shipping_cents: number;
  commission_rate_bps: number;
  commission_cents: number;
  seller_net_cents: number;
  total_cents: number;
  status: string;
  tracking_code: string | null;
  shipped_at: string | null;
  delivered_at: string | null;
  items: OrderItem[];
}

export interface Order {
  id: string;
  customer_id: string;
  currency: string;
  subtotal_cents: number;
  shipping_cents: number;
  total_cents: number;
  status: string;
  ship_name: string;
  ship_phone: string;
  ship_address: string;
  ship_city: string;
  ship_country: string;
  placed_at: string;
  paid_at: string | null;
  suborders: Suborder[];
}

export interface LedgerEntry {
  id: string;
  store_id: string | null;
  order_id: string | null;
  suborder_id: string | null;
  entry_type: string;
  amount_cents: number;
  currency: string;
  description: string;
  created_at: string;
}

export interface NotificationItem {
  id: string;
  type: string;
  title_ar: string;
  title_en: string;
  body_ar: string;
  body_en: string;
  is_read: boolean;
  created_at: string;
}

export interface StoreSummary {
  id: string;
  owner_id: string;
  name: string;
  slug: string;
  description?: string;
  status: string;
  created_at: string;
}

export interface AdminUser {
  id: string;
  email: string;
  full_name: string;
  role: Role;
  is_active: boolean;
  mfa_enabled: boolean;
  created_at: string;
}

export interface AuditEvent {
  id: number;
  occurred_at: string;
  actor_id: string | null;
  actor_role: string | null;
  action: string;
  resource_type: string | null;
  resource_id: string | null;
  store_id: string | null;
  request_id: string | null;
}

export interface ReturnItem {
  id: string;
  order_item_id: string;
  order_id: string;
  store_id: string;
  reason: string;
  status: string;
  created_at: string;
}

export interface Ticket {
  id: string;
  customer_id: string;
  order_id: string | null;
  subject: string;
  status: string;
  priority: string;
  assigned_to: string | null;
  created_at: string;
  updated_at: string;
}

export interface TicketMessageItem {
  id: string;
  author_id: string;
  author_role: string;
  body: string;
  is_internal: boolean;
  created_at: string;
}

export interface TicketDetail extends Ticket {
  messages: TicketMessageItem[];
}

export interface ReviewItem {
  id: string;
  author: string;
  rating: number;
  comment: string;
  created_at: string;
}

export interface ReviewList {
  items: ReviewItem[];
  average: number;
  count: number;
}

export interface AddressItem {
  id: string;
  label: string;
  name: string;
  phone: string;
  line1: string;
  city: string;
  country: string;
  is_default: boolean;
  created_at: string;
}

export interface QuestionAnswer {
  body: string;
  answered_at: string;
}

export interface ProductQuestion {
  id: string;
  product_id: string;
  body: string;
  author: string;
  answer: QuestionAnswer | null;
  created_at: string;
}

export interface SellerQuestion extends ProductQuestion {
  product_name_ar: string;
  product_name_en: string;
}

export interface AnalyticsPoint {
  date: string;
  gross_cents: number;
  orders: number;
}

export interface TopProduct {
  product_id: string | null;
  name_ar: string;
  name_en: string;
  quantity: number;
  revenue_cents: number;
}

export interface SellerAnalytics {
  days: number;
  currency: string;
  orders_count: number;
  gross_sales_cents: number;
  commission_cents: number;
  refunds_cents: number;
  commission_reversal_cents: number;
  net_revenue_cents: number;
  series: AnalyticsPoint[];
  top_products: TopProduct[];
}

export interface AdminRefund {
  id: string;
  order_id: string;
  store_id: string;
  customer_id: string;
  reason: string;
  status: string;
  created_at: string;
  decided_at: string | null;
}

export interface AdminReportSeriesPoint {
  date: string;
  gross_cents: number;
  commission_cents: number;
  orders: number;
}

export interface AdminReport {
  days: number;
  currency: string;
  orders_count: number;
  gross_sales_cents: number;
  commission_cents: number;
  refunds_cents: number;
  platform_revenue_cents: number;
  users_count: number;
  stores_count: number;
  products_count: number;
  series: AdminReportSeriesPoint[];
}

export interface SecuritySummary {
  active_sessions: number;
  failed_logins_24h: number;
  privileged_accounts: number;
  privileged_mfa_enabled: number;
  recent_events: AuditEvent[];
}

export interface MyReviewItem {
  id: string;
  product_id: string;
  product_name_ar: string;
  product_name_en: string;
  rating: number;
  comment: string;
  created_at: string;
}

export interface PlatformSettings {
  commission_rate_bps: number;
  updated_at: string | null;
}

export interface AdminProduct {
  id: string;
  store_id: string;
  slug: string;
  name_ar: string;
  name_en: string;
  price_cents: number;
  currency: string;
  stock_quantity: number;
  status: string;
  created_at: string;
}

export interface SellerReviewItem {
  id: string;
  product_id: string;
  product_name_ar: string;
  product_name_en: string;
  author: string;
  rating: number;
  comment: string;
  created_at: string;
}
