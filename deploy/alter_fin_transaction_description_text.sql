-- Altera as colunas description de fin_transaction e fin_cashflow_log de VARCHAR(500) para TEXT
-- Motivo: evitar erro StringDataRightTruncation ao agrupar múltiplos lançamentos (ou reagrupar lançamentos já consolidados)
-- e ao conciliar no extrato bancário (fin_cashflow_log).
-- No PostgreSQL, ALTER COLUMN VARCHAR(N) TYPE TEXT é uma alteração instantânea de metadados (sem rewrite de tabela).

ALTER TABLE fin_transaction
    ALTER COLUMN description TYPE TEXT;

ALTER TABLE fin_cashflow_log
    ALTER COLUMN description TYPE TEXT;
