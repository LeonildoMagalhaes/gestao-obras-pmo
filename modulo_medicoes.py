from datetime import date
import pandas as pd
import streamlit as st
from supabase import Client


def _fmt_moeda(valor: float) -> str:
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def renderizar_modulo_medicoes(
    supabase: Client,
    empreendimentos: list[dict],
    contratos: list[dict],
    eh_editor: bool
):
    st.title("📐 Metas, Submetas & Medições")

    if not empreendimentos:
        st.info("Cadastre primeiro um empreendimento na aba **Empreendimentos & Contratos**.")
        return

    # 1. Seleção do Empreendimento no topo da página
    opcoes_emp = {
        f"{e.get('numero_transferegov') or 'Sem Transferegov'} - {e['descricao']}": e
        for e in empreendimentos
    }
    emp_label = st.selectbox("Selecione o Empreendimento:", list(opcoes_emp.keys()))
    emp_atual = opcoes_emp[emp_label]

    contratos_emp = [c for c in contratos if c["empreendimento_id"] == emp_atual["id"]]
    if not contratos_emp:
        st.warning("Este empreendimento ainda não possui contratos vinculados. Vincule um contrato primeiro.")
        return

    # Busca metas, submetas e boletins no Supabase
    resp_metas = supabase.table("metas").select("*").order("codigo_meta").execute()
    todas_metas = resp_metas.data or []

    resp_submetas = supabase.table("submetas").select("*").order("codigo_submeta").execute()
    todas_submetas = resp_submetas.data or []

    resp_bm = supabase.table("boletins_medicao").select("*").order("periodo_fim").execute()
    todos_bms = resp_bm.data or []

    # Filtra apenas registros pertencentes aos contratos deste empreendimento
    ids_contratos_emp = {c["id"] for c in contratos_emp}
    metas_emp = [m for m in todas_metas if m.get("contrato_id") in ids_contratos_emp]
    ids_metas_emp = {m["id"] for m in metas_emp}
    submetas_emp = [s for s in todas_submetas if s.get("meta_id") in ids_metas_emp]
    bms_emp = [b for b in todos_bms if b.get("meta_id") in ids_metas_emp]

    # 2. Indicadores Resumidos do Empreendimento
    total_contratado = sum(float(c["valor_contrato"]) for c in contratos_emp)
    total_metas = sum(float(m["valor_meta"]) for m in metas_emp)
    total_medido = sum(float(b["valor_medido"]) for b in bms_emp)
    perc_exec_global = (total_medido / total_contratado * 100) if total_contratado > 0 else 0.0

    k1, k2, k3 = st.columns(3)
    k1.metric("Valor Contratado", _fmt_moeda(total_contratado))
    k2.metric("Total Planejado (Metas)", _fmt_moeda(total_metas))
    k3.metric("Total Medido Acumulado", _fmt_moeda(total_medido), f"{perc_exec_global:.2f}% do contratado")

    st.divider()

    # 3. Função interna para exibir a EAP e os Boletins
    def renderizar_visao_geral():
        st.subheader("Estrutura Analítica (Metas e Submetas)")
        if not metas_emp:
            st.info("Nenhuma meta cadastrada para este empreendimento ainda.")
        else:
            mapa_contratos = {
                c["id"]: f"{c['tipo_contrato']} ({c.get('numero_contrato') or 'S/N'})"
                for c in contratos_emp
            }
            linhas_eap = []
            for m in metas_emp:
                subs_da_meta = [s for s in submetas_emp if s.get("meta_id") == m["id"]]
                bms_da_meta = [b for b in bms_emp if b.get("meta_id") == m["id"]]
                medido_meta = sum(float(b["valor_medido"]) for b in bms_da_meta)
                val_meta = float(m["valor_meta"])
                perc_meta = (medido_meta / val_meta * 100) if val_meta > 0 else 0.0

                linhas_eap.append({
                    "Nível EAP": "🎯 Meta",
                    "Código": m.get("codigo_meta") or "-",
                    "Descrição": m["descricao"],
                    "Contrato": mapa_contratos.get(m["contrato_id"], "-"),
                    "Período": f"{m['data_inicio']} a {m['data_fim']}",
                    "Valor Planejado (R$)": val_meta,
                    "Valor Medido (R$)": medido_meta,
                    "Execução (%)": perc_meta
                })

                for s in subs_da_meta:
                    bms_da_sub = [b for b in bms_emp if b.get("submeta_id") == s["id"]]
                    medido_sub = sum(float(b["valor_medido"]) for b in bms_da_sub)
                    val_sub = float(s["valor_submeta"])
                    perc_sub = (medido_sub / val_sub * 100) if val_sub > 0 else 0.0

                    linhas_eap.append({
                        "Nível EAP": "   ↳ Submeta",
                        "Código": s.get("codigo_submeta") or "-",
                        "Descrição": s["descricao"],
                        "Contrato": mapa_contratos.get(m["contrato_id"], "-"),
                        "Período": f"{s['data_inicio']} a {s['data_fim']}",
                        "Valor Planejado (R$)": val_sub,
                        "Valor Medido (R$)": medido_sub,
                        "Execução (%)": perc_sub
                    })

            df_eap = pd.DataFrame(linhas_eap)
            st.dataframe(
                df_eap,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Valor Planejado (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                    "Valor Medido (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                    "Execução (%)": st.column_config.NumberColumn(format="%.2f%%")
                }
            )

        st.subheader("Histórico de Boletins de Medição")
        if not bms_emp:
            st.info("Nenhum boletim de medição lançado até o momento.")
        else:
            mapa_metas_nome = {m["id"]: f"{m.get('codigo_meta') or ''} - {m['descricao']}".strip(" -") for m in metas_emp}
            mapa_subs_nome = {s["id"]: f"{s.get('codigo_submeta') or ''} - {s['descricao']}".strip(" -") for s in submetas_emp}

            linhas_bm = []
            for b in bms_emp:
                linhas_bm.append({
                    "Nº BM": b["numero_bm"],
                    "Meta": mapa_metas_nome.get(b.get("meta_id"), "-"),
                    "Submeta": mapa_subs_nome.get(b.get("submeta_id"), "Direto na Meta"),
                    "Período": f"{b['periodo_inicio']} a {b['periodo_fim']}",
                    "Valor Medido (R$)": float(b["valor_medido"]),
                    "Percentual Item (%)": float(b["percentual_executado"])
                })

            st.dataframe(
                pd.DataFrame(linhas_bm),
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Valor Medido (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                    "Percentual Item (%)": st.column_config.NumberColumn(format="%.2f%%")
                }
            )

    # 4. Abas de Visualização e Cadastro (conforme perfil)
    if eh_editor:
        aba_visao, aba_meta, aba_submeta, aba_bm = st.tabs([
            "📊 Visão Geral (EAP & Medições)",
            "🎯 Nova Meta",
            "🧩 Nova Submeta",
            "📝 Lançar Medição (BM)"
        ])

        with aba_visao:
            renderizar_visao_geral()

        with aba_meta:
            opcoes_cont = {
                f"{c['tipo_contrato']} - {c.get('numero_contrato') or 'S/N'} ({_fmt_moeda(float(c['valor_contrato']))})": c["id"]
                for c in contratos_emp
            }
            with st.form("form_nova_meta", clear_on_submit=True):
                st.subheader("Cadastrar Meta no Contrato")
                cont_label = st.selectbox("Contrato Vinculado *", list(opcoes_cont.keys()))

                mc1, mc2, mc3 = st.columns([1, 3, 2])
                codigo_meta = mc1.text_input("Código", placeholder="Ex: 1 ou M1")
                descricao_meta = mc2.text_input("Descrição da Meta *")
                valor_meta = mc3.number_input("Valor da Meta (R$) *", min_value=0.0, step=1000.0, format="%.2f")

                md1, md2 = st.columns(2)
                inicio_meta = md1.date_input("Data de Início *", value=date.today(), format="DD/MM/YYYY")
                fim_meta = md2.date_input("Data de Término *", value=date.today(), format="DD/MM/YYYY")

                salvar_meta = st.form_submit_button("Salvar Meta", type="primary")
                if salvar_meta:
                    if not descricao_meta.strip() or valor_meta <= 0:
                        st.warning("Informe a **Descrição** e um **Valor** maior que zero.")
                    elif fim_meta < inicio_meta:
                        st.warning("A **Data de Término** não pode ser anterior à **Data de Início**.")
                    else:
                        dados_meta = {
                            "contrato_id": opcoes_cont[cont_label],
                            "codigo_meta": codigo_meta.strip() or None,
                            "descricao": descricao_meta.strip(),
                            "data_inicio": inicio_meta.isoformat(),
                            "data_fim": fim_meta.isoformat(),
                            "valor_meta": valor_meta
                        }
                        supabase.table("metas").insert(dados_meta).execute()
                        st.success("Meta cadastrada com sucesso!")
                        st.rerun()

        with aba_submeta:
            if not metas_emp:
                st.info("Cadastre primeiro uma **Meta** antes de adicionar submetas.")
            else:
                opcoes_metas = {
                    f"{m.get('codigo_meta') or 'Meta'} - {m['descricao']} ({_fmt_moeda(float(m['valor_meta']))})": m
                    for m in metas_emp
                }
                with st.form("form_nova_submeta", clear_on_submit=True):
                    st.subheader("Detalhar Submeta")
                    meta_label = st.selectbox("Meta Principal *", list(opcoes_metas.keys()))
                    meta_sel = opcoes_metas[meta_label]

                    sc1, sc2, sc3 = st.columns([1, 3, 2])
                    codigo_sub = sc1.text_input("Código", placeholder="Ex: 1.1")
                    descricao_sub = sc2.text_input("Descrição da Submeta *")
                    valor_sub = sc3.number_input("Valor da Submeta (R$) *", min_value=0.0, step=1000.0, format="%.2f")

                    sd1, sd2 = st.columns(2)
                    inicio_sub = sd1.date_input("Data de Início *", value=date.fromisoformat(meta_sel["data_inicio"]), format="DD/MM/YYYY")
                    fim_sub = sd2.date_input("Data de Término *", value=date.fromisoformat(meta_sel["data_fim"]), format="DD/MM/YYYY")

                    salvar_sub = st.form_submit_button("Salvar Submeta", type="primary")
                    if salvar_sub:
                        if not descricao_sub.strip() or valor_sub <= 0:
                            st.warning("Informe a **Descrição** e um **Valor** maior que zero.")
                        elif fim_sub < inicio_sub:
                            st.warning("A **Data de Término** não pode ser anterior à **Data de Início**.")
                        else:
                            dados_sub = {
                                "meta_id": meta_sel["id"],
                                "codigo_submeta": codigo_sub.strip() or None,
                                "descricao": descricao_sub.strip(),
                                "data_inicio": inicio_sub.isoformat(),
                                "data_fim": fim_sub.isoformat(),
                                "valor_submeta": valor_sub
                            }
                            supabase.table("submetas").insert(dados_sub).execute()
                            st.success("Submeta cadastrada com sucesso!")
                            st.rerun()

        with aba_bm:
            if not metas_emp:
                st.info("Cadastre primeiro uma **Meta** para lançar boletins de medição.")
            else:
                st.subheader("Registrar Boletim de Medição (BM)")
                opcoes_metas_bm = {
                    f"{m.get('codigo_meta') or 'Meta'} - {m['descricao']}": m
                    for m in metas_emp
                }
                meta_bm_label = st.selectbox("1. Selecione a Meta *", list(opcoes_metas_bm.keys()), key="sel_meta_bm")
                meta_bm_sel = opcoes_metas_bm[meta_bm_label]

                subs_filtradas = [s for s in submetas_emp if s.get("meta_id") == meta_bm_sel["id"]]
                opcoes_subs_bm = {"Medição direta na Meta (sem submeta)": None}
                for s in subs_filtradas:
                    rotulo_s = f"{s.get('codigo_submeta') or 'Submeta'} - {s['descricao']} ({_fmt_moeda(float(s['valor_submeta']))})"
                    opcoes_subs_bm[rotulo_s] = s

                with st.form("form_novo_bm", clear_on_submit=True):
                    sub_bm_label = st.selectbox("2. Selecione a Submeta (se houver)", list(opcoes_subs_bm.keys()))
                    sub_bm_sel = opcoes_subs_bm[sub_bm_label]

                    bc1, bc2, bc3, bc4 = st.columns(4)
                    numero_bm = bc1.text_input("Nº do Boletim (BM) *", placeholder="Ex: BM-01")
                    valor_medido = bc2.number_input("Valor Medido no Período (R$) *", min_value=0.0, step=1000.0, format="%.2f")
                    periodo_inicio = bc3.date_input("Início do Período *", value=date.today(), format="DD/MM/YYYY")
                    periodo_fim = bc4.date_input("Fim do Período *", value=date.today(), format="DD/MM/YYYY")

                    salvar_bm = st.form_submit_button("Registrar Boletim de Medição", type="primary")
                    if salvar_bm:
                        if not numero_bm.strip() or valor_medido <= 0:
                            st.warning("Informe o **Nº do Boletim** e um **Valor Medido** maior que zero.")
                        elif periodo_fim < periodo_inicio:
                            st.warning("O **Fim do Período** não pode ser anterior ao **Início**.")
                        else:
                            valor_referencia = (
                                float(sub_bm_sel["valor_submeta"])
                                if sub_bm_sel is not None
                                else float(meta_bm_sel["valor_meta"])
                            )
                            percentual_calc = round((valor_medido / valor_referencia) * 100, 4) if valor_referencia > 0 else 0.0

                            dados_bm = {
                                "meta_id": meta_bm_sel["id"],
                                "submeta_id": sub_bm_sel["id"] if sub_bm_sel is not None else None,
                                "numero_bm": numero_bm.strip(),
                                "periodo_inicio": periodo_inicio.isoformat(),
                                "periodo_fim": periodo_fim.isoformat(),
                                "valor_medido": valor_medido,
                                "percentual_executado": percentual_calc
                            }
                            supabase.table("boletins_medicao").insert(dados_bm).execute()
                            st.success(f"Boletim **{numero_bm.strip()}** registrado ({percentual_calc:.2f}% do item)!")
                            st.rerun()
    else:
        renderizar_visao_geral()
