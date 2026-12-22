-- one invoice per customer per period; reruns must not duplicate
CREATE UNIQUE INDEX idx_invoices_customer_period ON invoices(customer_id, period_start);
