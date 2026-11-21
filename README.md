# 🏗️ Sistema de Acompanhamento Físico-Financeiro de Obras (PMO)

Aplicação web desenvolvida para monitoramento individualizado e consolidado de empreendimentos de infraestrutura, contratos, cronogramas e boletins de medição.

## 🎯 Funcionalidades Principais
* **Autenticação:** Acesso restrito via tela de login.
* **Gestão de Empreendimentos e Contratos:** Cadastro de dados do Transferegov, Ação, PO, Id_Governa, coordenadas geográficas e múltiplos contratos por obra (Execução, Supervisão, etc.).
* **Planejamento (Gantt e Curva S):** Estruturação em Metas e Submetas com distribuição linear do cronograma financeiro previsto.
* **Boletins de Medição (BM):** Lançamento por percentual ou valor financeiro com cálculo automático de avanço ponderado.
* **Geolocalização e Exportação:** Visualização em mapa de satélite e exportação/importação de dados em planilhas Excel.

## 🛠️ Tecnologias
* **Interface & Dashboard:** Python, Streamlit, Plotly, Folium
* **Banco de Dados:** PostgreSQL (Supabase)
