ALTER TABLE empreendimentos
  ADD COLUMN IF NOT EXISTS uf VARCHAR(2) CHECK (
    uf IN (
      'AC','AL','AP','AM','BA','CE','DF','ES','GO','MA','MT','MS','MG',
      'PA','PB','PR','PE','PI','RJ','RN','RS','RO','RR','SC','SP','SE','TO'
    )
  ),
  ADD COLUMN IF NOT EXISTS municipio TEXT,
  ADD COLUMN IF NOT EXISTS modalidade TEXT,
  ADD COLUMN IF NOT EXISTS situacao TEXT,
  ADD COLUMN IF NOT EXISTS valor_repasse NUMERIC(15, 2),
  ADD COLUMN IF NOT EXISTS nivel TEXT;
