SET NOCOUNT ON;
DECLARE @from date = '20250101', @cut date = '20260101', @to date = '20270101';
DECLARE @sales TABLE (customer int, sold_at datetime2, revenue decimal(12,2), weight decimal(12,2));
INSERT @sales VALUES
(1, '2024-12-31T23:59:59', 999, 1),
(1, '2025-01-01T00:00:00', 11, 2),
(1, '2025-12-31T23:59:59', 2, 1),
(1, '2026-01-01T00:00:00', 20, 0),
(1, '2026-02-01T00:00:00', NULL, 0),
(1, '2027-01-01T00:00:00', 999, 1);
DECLARE @result TABLE (customer int, net_2025 decimal(12,2), net_2026 decimal(12,2), unit_2026 decimal(12,2));
INSERT @result
SELECT customer,
       SUM(CASE WHEN sold_at < @cut THEN COALESCE(revenue,0) ELSE 0 END),
       SUM(CASE WHEN sold_at >= @cut THEN COALESCE(revenue,0) ELSE 0 END),
       SUM(CASE WHEN sold_at >= @cut THEN COALESCE(revenue,0) ELSE 0 END)
        / NULLIF(SUM(CASE WHEN sold_at >= @cut THEN weight ELSE 0 END),0)
FROM @sales
WHERE sold_at >= @from AND sold_at < @to
GROUP BY customer;
IF (SELECT COUNT(*) FROM @result) <> 1
    THROW 50001, 'Wrong fixture row count', 1;
IF NOT EXISTS (SELECT 1 FROM @result WHERE customer=1 AND net_2025=13 AND net_2026=20 AND unit_2026 IS NULL)
    THROW 50002, 'Wrong fixture totals', 1;
SELECT * FROM @result;
