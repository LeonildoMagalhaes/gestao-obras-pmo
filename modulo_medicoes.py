from datetime import date
import pandas as pd
import streamlit as st
from supabase import Client


def _fmt_moeda(valor: float) -> str:
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _medido_meta(meta_id: str, bms_emp: list[dict]) -> float:
    return sum(float(b["valor_medido"]) for b in bms_emp if b.get("meta_id") == meta_id)


def _medido_submeta(submeta_id: str, bms_emp: list[dict]) -> float:
    return sum(float(b["valor_medido"]) for b in bms_emp if b.get("submeta_id") == submeta_id)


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
    saldo_metas = max(total_metas - total_medido, 0.0)
    perc_exec_global = (total_medido / total_contratado * 100) if total_contratado > 0 else 0.0

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Valor Contratado", _fmt_moeda(total_contratado))
    k2.metric("Total Planejado (Metas)", _fmt_moeda(total_metas))
    k3.metric("Total Medido Acumulado", _fmt_moeda(total_medido), f"{perc_exec_global:.2f}% do contratado")
    k4.metric("Saldo a Medir (Metas)", _fmt_moeda(saldo_metas))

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
                medido_meta = _medido_meta(m["id"], bms_emp)
                val_meta = float(m["valor_meta"])
                saldo_meta = max(val_meta - medido_meta, 0.0)
                perc_meta = (medido_meta / val_meta * 100) if val_meta > 0 else 0.0

                linhas_eap.append({
                    "Nível EAP": "🎯 Meta",
                    "Código": m.get("codigo_meta") or "-",
                    "Descrição": m["descricao"],
                    "Contrato": mapa_contratos.get(m["contrato_id"], "-"),
                    "Período": f"{m['data_inicio']} a {m['data_fim']}",
                    "Valor Planejado (R$)": val_meta,
                    "Valor Medido (R$)": medido_meta,
                    "Saldo a Medir (R$)": saldo_meta,
                    "Execução (%)": perc_meta
                })

                for s in subs_da_meta:
                    medido_sub = _medido_submeta(s["id"], bms_emp)
                    val_sub = float(s["valor_submeta"])
                    saldo_sub = max(val_sub - medido_sub, 0.0)
                    perc_sub = (medido_sub / val_sub * 100) if val_sub > 0 else 0.0

                    linhas_eap.append({
                        "Nível EAP": "   ↳ Submeta",
                        "Código": s.get("codigo_submeta") or "-",
                        "Descrição": s["descricao"],
                        "Contrato": mapa_contratos.get(m["contrato_id"], "-"),
                        "Período": f"{s['data_inicio']} a {s['data_fim']}",
                        "Valor Planejado (R$)": val_sub,
                        "Valor Medido (R$)": medido_sub,
                        "Saldo a Medir (R$)": saldo_sub,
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
                    "Saldo a Medir (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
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

    # 4. Abas de Visualização, Cadastro e Gestão Avançada
    if eh_editor:
        (
            aba_visao,
            aba_meta,
            aba_submeta,
            aba_bm,
            aba_editar,
            aba_desmembrar,
            aba_reajuste
        ) = st.tabs([
            "📊 Visão Geral",
            "🎯 Nova Meta",
            "🧩 Nova Submeta",
            "📝 Lançar Medição (BM)",
            "✏️ Editar Meta/Submeta",
            "✂️ Desmembrar Saldo",
            "📈 Reajuste por Índice"
        ])

        with aba_visao:
            renderizar_visao_geral()

        with aba_meta:
            opcoes_cont = {
                f"{c['tipo_contrato']} - {c.get('numero_contrato') or 'S/N'} ({_fmt_moeda(float(c['valor_contrato']))})": c
                for c in contratos_emp
            }
            cont_label = st.selectbox("Contrato Vinculado *", list(opcoes_cont.keys()), key="sel_cont_nova_meta")
            cont_sel = opcoes_cont[cont_label]
            soma_metas_cont = sum(float(m["valor_meta"]) for m in metas_emp if m.get("contrato_id") == cont_sel["id"])
            saldo_cont_alocar = max(float(cont_sel["valor_contrato"]) - soma_metas_cont, 0.0)
            st.caption(f"Saldo do contrato disponível para novas metas: **{_fmt_moeda(saldo_cont_alocar)}**")

            with st.form("form_nova_meta", clear_on_submit=True):
                st.subheader("Cadastrar Meta no Contrato")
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
                    elif valor_meta > saldo_cont_alocar + 0.01:
                        st.error(
                            f"O valor da meta ({_fmt_moeda(valor_meta)}) ultrapassa o saldo disponível no contrato "
                            f"({_fmt_moeda(saldo_cont_alocar)}). Edite primeiro o valor do contrato se houver aditivo."
                        )
                    else:
                        dados_meta = {
                            "contrato_id": cont_sel["id"],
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
                meta_label = st.selectbox("Meta Principal *", list(opcoes_metas.keys()), key="sel_meta_nova_sub")
                meta_sel = opcoes_metas[meta_label]
                soma_subs_exist = sum(float(s["valor_submeta"]) for s in submetas_emp if s.get("meta_id") == meta_sel["id"])
                saldo_meta_alocar = max(float(meta_sel["valor_meta"]) - soma_subs_exist, 0.0)
                st.caption(f"Saldo da meta disponível para novas submetas: **{_fmt_moeda(saldo_meta_alocar)}**")

                with st.form("form_nova_submeta", clear_on_submit=True):
                    st.subheader("Detalhar Submeta")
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
                        elif valor_sub > saldo_meta_alocar + 0.01:
                            st.error(
                                f"O valor da submeta ({_fmt_moeda(valor_sub)}) ultrapassa o saldo disponível da meta "
                                f"({_fmt_moeda(saldo_meta_alocar)})."
                            )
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
                if subs_filtradas:
                    opcoes_subs_bm = {
                        f"{s.get('codigo_submeta') or 'Submeta'} - {s['descricao']} ({_fmt_moeda(float(s['valor_submeta']))})": s
                        for s in subs_filtradas
                    }
                    sub_bm_label = st.selectbox("2. Selecione a Submeta *", list(opcoes_subs_bm.keys()), key="sel_sub_bm")
                    sub_bm_sel = opcoes_subs_bm[sub_bm_label]
                    valor_referencia = float(sub_bm_sel["valor_submeta"])
                    ja_medido_item = _medido_submeta(sub_bm_sel["id"], bms_emp)
                else:
                    sub_bm_sel = None
                    valor_referencia = float(meta_bm_sel["valor_meta"])
                    ja_medido_item = _medido_meta(meta_bm_sel["id"], bms_emp)

                saldo_item = max(valor_referencia - ja_medido_item, 0.0)
                bm_k1, bm_k2, bm_k3 = st.columns(3)
                bm_k1.metric("Valor Vigente do Item", _fmt_moeda(valor_referencia))
                bm_k2.metric("Já Medido", _fmt_moeda(ja_medido_item))
                bm_k3.metric("Saldo Disponível", _fmt_moeda(saldo_item))

                with st.form("form_novo_bm", clear_on_submit=True):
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
                        elif valor_medido > saldo_item + 0.01:
                            st.error(
                                f"O valor medido ({_fmt_moeda(valor_medido)}) excede o saldo disponível do item "
                                f"({_fmt_moeda(saldo_item)}). Caso haja aditivo ou reajuste, atualize primeiro o valor do item."
                            )
                        else:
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

        with aba_editar:
            if not metas_emp:
                st.info("Nenhuma meta cadastrada para editar.")
            else:
                tipo_edicao = st.radio(
                    "O que você deseja editar?",
                    ["Editar Meta", "Editar Submeta"],
                    horizontal=True,
                    key="radio_tipo_edicao_eap"
                )

                if tipo_edicao == "Editar Meta":
                    opcoes_m_ed = {
                        f"{m.get('codigo_meta') or 'Meta'} - {m['descricao']} ({_fmt_moeda(float(m['valor_meta']))})": m
                        for m in metas_emp
                    }
                    m_ed_label = st.selectbox("Selecione a Meta:", list(opcoes_m_ed.keys()), key="sel_meta_editar")
                    m_ed = opcoes_m_ed[m_ed_label]

                    val_m_atual = float(m_ed["valor_meta"])
                    med_m_atual = _medido_meta(m_ed["id"], bms_emp)
                    soma_subs_m = sum(float(s["valor_submeta"]) for s in submetas_emp if s.get("meta_id") == m_ed["id"])
                    piso_m = max(med_m_atual, soma_subs_m)

                    cont_da_meta = next((c for c in contratos_emp if c["id"] == m_ed["contrato_id"]), None)
                    outras_metas_cont = sum(
                        float(m["valor_meta"]) for m in metas_emp
                        if m.get("contrato_id") == m_ed["contrato_id"] and m["id"] != m_ed["id"]
                    )
                    teto_m = (float(cont_da_meta["valor_contrato"]) - outras_metas_cont) if cont_da_meta else val_m_atual

                    em1, em2, em3, em4 = st.columns(4)
                    em1.metric("Valor Atual", _fmt_moeda(val_m_atual))
                    em2.metric("Já Medido (BMs)", _fmt_moeda(med_m_atual))
                    em3.metric("Piso Mínimo Permitido", _fmt_moeda(piso_m))
                    em4.metric("Teto no Contrato", _fmt_moeda(max(teto_m, val_m_atual)))

                    with st.form(f"form_editar_meta_{m_ed['id']}"):
                        ec1, ec2, ec3 = st.columns([1, 3, 2])
                        ed_cod_m = ec1.text_input("Código", value=m_ed.get("codigo_meta") or "")
                        ed_desc_m = ec2.text_input("Descrição da Meta *", value=m_ed["descricao"])
                        ed_val_m = ec3.number_input(
                            "Valor da Meta (R$) *",
                            min_value=0.0,
                            value=val_m_atual,
                            step=1000.0,
                            format="%.2f"
                        )

                        ed_d1, ed_d2 = st.columns(2)
                        ed_ini_m = ed_d1.date_input("Data de Início *", value=date.fromisoformat(m_ed["data_inicio"]), format="DD/MM/YYYY")
                        ed_fim_m = ed_d2.date_input("Data de Término *", value=date.fromisoformat(m_ed["data_fim"]), format="DD/MM/YYYY")

                        if st.form_submit_button("Salvar Alterações da Meta", type="primary"):
                            if not ed_desc_m.strip() or ed_val_m <= 0:
                                st.warning("Informe a **Descrição** e um **Valor** maior que zero.")
                            elif ed_fim_m < ed_ini_m:
                                st.warning("A **Data de Término** não pode ser anterior à **Data de Início**.")
                            elif ed_val_m < piso_m - 0.01:
                                st.error(
                                    f"O valor da meta ({_fmt_moeda(ed_val_m)}) não pode ser inferior ao já medido "
                                    f"ou à soma das submetas ({_fmt_moeda(piso_m)})."
                                )
                            elif ed_val_m > teto_m + 0.01:
                                st.error(
                                    f"O valor informado ({_fmt_moeda(ed_val_m)}) ultrapassa o teto disponível no contrato "
                                    f"({_fmt_moeda(teto_m)}). Edite primeiro o valor do contrato."
                                )
                            else:
                                payload_m = {
                                    "codigo_meta": ed_cod_m.strip() or None,
                                    "descricao": ed_desc_m.strip(),
                                    "data_inicio": ed_ini_m.isoformat(),
                                    "data_fim": ed_fim_m.isoformat(),
                                    "valor_meta": round(ed_val_m, 2)
                                }
                                if abs(ed_val_m - val_m_atual) > 0.01:
                                    payload_m["distribuicao_anual"] = None

                                supabase.table("metas").update(payload_m).eq("id", m_ed["id"]).execute()
                                st.success("Meta atualizada com sucesso!")
                                st.rerun()

                else:
                    if not submetas_emp:
                        st.info("Nenhuma submeta cadastrada para editar.")
                    else:
                        metas_com_subs = [
                            m for m in metas_emp
                            if any(s.get("meta_id") == m["id"] for s in submetas_emp)
                        ]
                        opcoes_m_pai = {
                            f"{m.get('codigo_meta') or 'Meta'} - {m['descricao']}": m
                            for m in metas_com_subs
                        }
                        m_pai_label = st.selectbox("1. Selecione a Meta Principal:", list(opcoes_m_pai.keys()), key="sel_mpai_ed_sub")
                        m_pai = opcoes_m_pai[m_pai_label]

                        subs_m_pai = [s for s in submetas_emp if s.get("meta_id") == m_pai["id"]]
                        opcoes_s_ed = {
                            f"{s.get('codigo_submeta') or 'Submeta'} - {s['descricao']} ({_fmt_moeda(float(s['valor_submeta']))})": s
                            for s in subs_m_pai
                        }
                        s_ed_label = st.selectbox("2. Selecione a Submeta:", list(opcoes_s_ed.keys()), key="sel_sub_editar")
                        s_ed = opcoes_s_ed[s_ed_label]

                        val_s_atual = float(s_ed["valor_submeta"])
                        med_s_atual = _medido_submeta(s_ed["id"], bms_emp)
                        soma_outras_subs = sum(float(s["valor_submeta"]) for s in subs_m_pai if s["id"] != s_ed["id"])
                        val_mpai_atual = float(m_pai["valor_meta"])
                        teto_s_na_meta = max(val_mpai_atual - soma_outras_subs, val_s_atual)

                        cont_mpai = next((c for c in contratos_emp if c["id"] == m_pai["contrato_id"]), None)
                        outras_metas_cont = sum(
                            float(m["valor_meta"]) for m in metas_emp
                            if m.get("contrato_id") == m_pai["contrato_id"] and m["id"] != m_pai["id"]
                        )
                        saldo_livre_contrato = max((float(cont_mpai["valor_contrato"]) - outras_metas_cont - val_mpai_atual), 0.0) if cont_mpai else 0.0

                        es1, es2, es3, es4 = st.columns(4)
                        es1.metric("Valor Atual Submeta", _fmt_moeda(val_s_atual))
                        es2.metric("Já Medido (BMs)", _fmt_moeda(med_s_atual))
                        es3.metric("Teto Atual na Meta", _fmt_moeda(teto_s_na_meta))
                        es4.metric("Folga no Contrato", _fmt_moeda(saldo_livre_contrato))

                        with st.form(f"form_editar_submeta_{s_ed['id']}"):
                            esc1, esc2, esc3 = st.columns([1, 3, 2])
                            ed_cod_s = esc1.text_input("Código", value=s_ed.get("codigo_submeta") or "")
                            ed_desc_s = esc2.text_input("Descrição da Submeta *", value=s_ed["descricao"])
                            ed_val_s = esc3.number_input(
                                "Valor da Submeta (R$) *",
                                min_value=0.0,
                                value=val_s_atual,
                                step=1000.0,
                                format="%.2f"
                            )

                            es_d1, es_d2 = st.columns(2)
                            ed_ini_s = es_d1.date_input("Data de Início *", value=date.fromisoformat(s_ed["data_inicio"]), format="DD/MM/YYYY")
                            ed_fim_s = es_d2.date_input("Data de Término *", value=date.fromisoformat(s_ed["data_fim"]), format="DD/MM/YYYY")

                            ajustar_meta_pai = st.checkbox(
                                "Aumentar automaticamente o valor da Meta principal caso a nova soma das submetas ultrapasse o valor atual da Meta (dentro do teto do contrato)",
                                value=True
                            )

                            if st.form_submit_button("Salvar Alterações da Submeta", type="primary"):
                                nova_soma_subs = soma_outras_subs + ed_val_s
                                excesso_meta = max(nova_soma_subs - val_mpai_atual, 0.0)

                                if not ed_desc_s.strip() or ed_val_s <= 0:
                                    st.warning("Informe a **Descrição** e um **Valor** maior que zero.")
                                elif ed_fim_s < ed_ini_s:
                                    st.warning("A **Data de Término** não pode ser anterior à **Data de Início**.")
                                elif ed_val_s < med_s_atual - 0.01:
                                    st.error(
                                        f"O valor da submeta ({_fmt_moeda(ed_val_s)}) não pode ser menor que o valor já medido "
                                        f"({_fmt_moeda(med_s_atual)})."
                                    )
                                elif excesso_meta > 0.01 and not ajustar_meta_pai:
                                    st.error(
                                        f"A soma das submetas ({_fmt_moeda(nova_soma_subs)}) ultrapassa o valor da Meta principal "
                                        f"({_fmt_moeda(val_mpai_atual)}). Marque a opção acima ou edite primeiro a Meta."
                                    )
                                elif excesso_meta > saldo_livre_contrato + 0.01:
                                    st.error(
                                        f"O acréscimo de {_fmt_moeda(excesso_meta)} excede o saldo disponível no contrato "
                                        f"({_fmt_moeda(saldo_livre_contrato)})."
                                    )
                                else:
                                    payload_s = {
                                        "codigo_submeta": ed_cod_s.strip() or None,
                                        "descricao": ed_desc_s.strip(),
                                        "data_inicio": ed_ini_s.isoformat(),
                                        "data_fim": ed_fim_s.isoformat(),
                                        "valor_submeta": round(ed_val_s, 2)
                                    }
                                    if abs(ed_val_s - val_s_atual) > 0.01:
                                        payload_s["distribuicao_anual"] = None

                                    supabase.table("submetas").update(payload_s).eq("id", s_ed["id"]).execute()

                                    if excesso_meta > 0.01 and ajustar_meta_pai:
                                        supabase.table("metas").update({
                                            "valor_meta": round(nova_soma_subs, 2),
                                            "distribuicao_anual": None
                                        }).eq("id", m_pai["id"]).execute()

                                    st.success("Submeta atualizada com sucesso!")
                                    st.rerun()

        with aba_desmembrar:
            st.caption(
                "Transfere parte do **saldo ainda não medido** de um item para criar um novo item independente, "
                "preservando todos os Boletins de Medição já lançados no item original."
            )
            if not metas_emp:
                st.info("Nenhuma meta cadastrada para desmembrar.")
            else:
                nivel_desm = st.radio(
                    "Nível do Desmembramento:",
                    ["Desmembrar Meta (cria nova Meta)", "Desmembrar Submeta (cria nova Submeta)"],
                    horizontal=True,
                    key="radio_nivel_desmembrar"
                )

                if nivel_desm.startswith("Desmembrar Meta"):
                    opcoes_m_desm = {
                        f"{m.get('codigo_meta') or 'Meta'} - {m['descricao']} ({_fmt_moeda(float(m['valor_meta']))})": m
                        for m in metas_emp
                    }
                    m_desm_label = st.selectbox("Selecione a Meta de Origem:", list(opcoes_m_desm.keys()), key="sel_m_desm")
                    m_orig = opcoes_m_desm[m_desm_label]

                    val_m_orig = float(m_orig["valor_meta"])
                    med_m_orig = _medido_meta(m_orig["id"], bms_emp)
                    soma_subs_orig = sum(float(s["valor_submeta"]) for s in submetas_emp if s.get("meta_id") == m_orig["id"])
                    comprometido_m = max(med_m_orig, soma_subs_orig)
                    saldo_desm_m = max(val_m_orig - comprometido_m, 0.0)

                    dm1, dm2, dm3 = st.columns(3)
                    dm1.metric("Valor Atual da Meta", _fmt_moeda(val_m_orig))
                    dm2.metric("Comprometido (Medido / Submetas)", _fmt_moeda(comprometido_m))
                    dm3.metric("Saldo Livre para Desmembrar", _fmt_moeda(saldo_desm_m))

                    if saldo_desm_m <= 0.01:
                        st.warning(
                            "Esta meta não possui saldo livre direto para desmembrar (todo o valor já foi medido ou "
                            "está detalhado em submetas). Caso ela possua submetas, selecione **Desmembrar Submeta** acima."
                        )
                    else:
                        with st.form(f"form_desm_meta_{m_orig['id']}", clear_on_submit=True):
                            st.subheader("Dados da Nova Meta Desmembrada")
                            dc1, dc2, dc3 = st.columns([1, 3, 2])
                            novo_cod_m = dc1.text_input("Código Nova Meta", placeholder="Ex: 2")
                            nova_desc_m = dc2.text_input("Descrição da Nova Meta *")
                            val_transferir_m = dc3.number_input(
                                "Valor a Desmembrar (R$) *",
                                min_value=0.0,
                                max_value=float(saldo_desm_m),
                                step=1000.0,
                                format="%.2f"
                            )

                            dd1, dd2 = st.columns(2)
                            nova_ini_m = dd1.date_input("Início *", value=date.fromisoformat(m_orig["data_inicio"]), format="DD/MM/YYYY")
                            nova_fim_m = dd2.date_input("Término *", value=date.fromisoformat(m_orig["data_fim"]), format="DD/MM/YYYY")

                            if st.form_submit_button("✂️ Confirmar Desmembramento da Meta", type="primary"):
                                if not nova_desc_m.strip() or val_transferir_m <= 0:
                                    st.warning("Informe a **Descrição** e um **Valor** maior que zero.")
                                elif nova_fim_m < nova_ini_m:
                                    st.warning("A **Data de Término** não pode ser anterior à **Data de Início**.")
                                elif val_transferir_m > saldo_desm_m + 0.01:
                                    st.error("O valor a desmembrar excede o saldo livre disponível.")
                                else:
                                    novo_val_orig = round(val_m_orig - val_transferir_m, 2)
                                    supabase.table("metas").update({
                                        "valor_meta": novo_val_orig,
                                        "distribuicao_anual": None
                                    }).eq("id", m_orig["id"]).execute()

                                    supabase.table("metas").insert({
                                        "contrato_id": m_orig["contrato_id"],
                                        "codigo_meta": novo_cod_m.strip() or None,
                                        "descricao": nova_desc_m.strip(),
                                        "data_inicio": nova_ini_m.isoformat(),
                                        "data_fim": nova_fim_m.isoformat(),
                                        "valor_meta": round(val_transferir_m, 2)
                                    }).execute()

                                    st.success(
                                        f"Meta desmembrada! Origem passou para **{_fmt_moeda(novo_val_orig)}** "
                                        f"e a nova meta foi criada com **{_fmt_moeda(val_transferir_m)}**."
                                    )
                                    st.rerun()

                else:
                    if not submetas_emp:
                        st.info("Nenhuma submeta cadastrada para desmembrar.")
                    else:
                        metas_com_subs = [
                            m for m in metas_emp
                            if any(s.get("meta_id") == m["id"] for s in submetas_emp)
                        ]
                        opcoes_mp_desm = {
                            f"{m.get('codigo_meta') or 'Meta'} - {m['descricao']}": m
                            for m in metas_com_subs
                        }
                        mp_desm_label = st.selectbox("1. Selecione a Meta:", list(opcoes_mp_desm.keys()), key="sel_mp_desm_sub")
                        mp_orig = opcoes_mp_desm[mp_desm_label]

                        subs_mp = [s for s in submetas_emp if s.get("meta_id") == mp_orig["id"]]
                        opcoes_s_desm = {
                            f"{s.get('codigo_submeta') or 'Submeta'} - {s['descricao']} ({_fmt_moeda(float(s['valor_submeta']))})": s
                            for s in subs_mp
                        }
                        s_desm_label = st.selectbox("2. Selecione a Submeta de Origem:", list(opcoes_s_desm.keys()), key="sel_s_desm")
                        s_orig = opcoes_s_desm[s_desm_label]

                        val_s_orig = float(s_orig["valor_submeta"])
                        med_s_orig = _medido_submeta(s_orig["id"], bms_emp)
                        saldo_desm_s = max(val_s_orig - med_s_orig, 0.0)

                        ds1, ds2, ds3 = st.columns(3)
                        ds1.metric("Valor Atual da Submeta", _fmt_moeda(val_s_orig))
                        ds2.metric("Já Medido (Preservado)", _fmt_moeda(med_s_orig))
                        ds3.metric("Saldo Disponível para Desmembrar", _fmt_moeda(saldo_desm_s))

                        if saldo_desm_s <= 0.01:
                            st.warning("Esta submeta já está 100% medida e não possui saldo disponível para desmembrar.")
                        else:
                            with st.form(f"form_desm_sub_{s_orig['id']}", clear_on_submit=True):
                                st.subheader("Dados da Nova Submeta Desmembrada")
                                dsc1, dsc2, dsc3 = st.columns([1, 3, 2])
                                novo_cod_s = dsc1.text_input("Código Nova Submeta", placeholder="Ex: 1.2")
                                nova_desc_s = dsc2.text_input("Descrição da Nova Submeta *")
                                val_transferir_s = dsc3.number_input(
                                    "Valor a Desmembrar (R$) *",
                                    min_value=0.0,
                                    max_value=float(saldo_desm_s),
                                    step=1000.0,
                                    format="%.2f"
                                )

                                dsd1, dsd2 = st.columns(2)
                                nova_ini_s = dsd1.date_input("Início *", value=date.fromisoformat(s_orig["data_inicio"]), format="DD/MM/YYYY")
                                nova_fim_s = dsd2.date_input("Término *", value=date.fromisoformat(s_orig["data_fim"]), format="DD/MM/YYYY")

                                if st.form_submit_button("✂️ Confirmar Desmembramento da Submeta", type="primary"):
                                    if not nova_desc_s.strip() or val_transferir_s <= 0:
                                        st.warning("Informe a **Descrição** e um **Valor** maior que zero.")
                                    elif nova_fim_s < nova_ini_s:
                                        st.warning("A **Data de Término** não pode ser anterior à **Data de Início**.")
                                    elif val_transferir_s > saldo_desm_s + 0.01:
                                        st.error("O valor a desmembrar excede o saldo disponível.")
                                    else:
                                        novo_val_s_orig = round(val_s_orig - val_transferir_s, 2)
                                        supabase.table("submetas").update({
                                            "valor_submeta": novo_val_s_orig,
                                            "distribuicao_anual": None
                                        }).eq("id", s_orig["id"]).execute()

                                        supabase.table("submetas").insert({
                                            "meta_id": mp_orig["id"],
                                            "codigo_submeta": novo_cod_s.strip() or None,
                                            "descricao": nova_desc_s.strip(),
                                            "data_inicio": nova_ini_s.isoformat(),
                                            "data_fim": nova_fim_s.isoformat(),
                                            "valor_submeta": round(val_transferir_s, 2)
                                        }).execute()

                                        st.success(
                                            f"Submeta desmembrada! Origem passou para **{_fmt_moeda(novo_val_s_orig)}** "
                                            f"e a nova submeta foi criada com **{_fmt_moeda(val_transferir_s)}**."
                                        )
                                        st.rerun()

        with aba_reajuste:
            st.caption(
                "Aplica o percentual de reajustamento (INCC, SINAPI, IPCA, DNIT etc.) **estritamente sobre o saldo a medir**. "
                "Boletins de Medição já executados permanecem inalterados."
            )
            if not metas_emp:
                st.info("Cadastre primeiro metas e submetas para aplicar reajustes.")
            else:
                opcoes_cont_reaj = {
                    f"{c['tipo_contrato']} - {c.get('numero_contrato') or 'S/N'} ({_fmt_moeda(float(c['valor_contrato']))})": c
                    for c in contratos_emp
                }
                rc1, rc2, rc3 = st.columns([2, 2, 1.3])
                cont_reaj_label = rc1.selectbox("1. Contrato:", list(opcoes_cont_reaj.keys()), key="sel_cont_reajuste")
                cont_reaj = opcoes_cont_reaj[cont_reaj_label]

                metas_do_cont_reaj = [m for m in metas_emp if m.get("contrato_id") == cont_reaj["id"]]
                if not metas_do_cont_reaj:
                    st.warning("Este contrato ainda não possui metas vinculadas.")
                else:
                    escopo_reaj = rc2.selectbox(
                        "2. Escopo de Aplicação:",
                        ["Todo o Contrato (todas as metas/submetas)", "Meta Específica", "Submeta Específica"],
                        key="sel_escopo_reajuste"
                    )
                    indice_perc = rc3.number_input(
                        "3. Índice (%):",
                        min_value=-50.0,
                        max_value=500.0,
                        value=0.0,
                        step=0.1,
                        format="%.4f",
                        help="Ex.: 4,8500 para reajuste positivo de 4,85% sobre o saldo."
                    )

                    meta_alvo_reaj = None
                    sub_alvo_reaj = None

                    if escopo_reaj == "Meta Específica":
                        op_m_r = {
                            f"{m.get('codigo_meta') or 'Meta'} - {m['descricao']}": m
                            for m in metas_do_cont_reaj
                        }
                        m_r_lbl = st.selectbox("Selecione a Meta:", list(op_m_r.keys()), key="sel_meta_reajuste")
                        meta_alvo_reaj = op_m_r[m_r_lbl]

                    elif escopo_reaj == "Submeta Específica":
                        subs_cont_reaj = [
                            s for s in submetas_emp
                            if s.get("meta_id") in {m["id"] for m in metas_do_cont_reaj}
                        ]
                        if not subs_cont_reaj:
                            st.warning("As metas deste contrato não possuem submetas detalhadas.")
                        else:
                            mapa_m_lookup = {m["id"]: m for m in metas_do_cont_reaj}
                            op_s_r = {
                                f"[{mapa_m_lookup[s['meta_id']].get('codigo_meta') or 'M'} ↳ {s.get('codigo_submeta') or 'S'}] {s['descricao']}": s
                                for s in subs_cont_reaj
                            }
                            s_r_lbl = st.selectbox("Selecione a Submeta:", list(op_s_r.keys()), key="sel_sub_reajuste")
                            sub_alvo_reaj = op_s_r[s_r_lbl]
                            meta_alvo_reaj = mapa_m_lookup[sub_alvo_reaj["meta_id"]]

                    fator = indice_perc / 100.0
                    preview_linhas = []
                    updates_subs_reaj: list[tuple[str, float]] = []
                    updates_metas_reaj: list[tuple[str, float]] = []

                    metas_para_calcular = (
                        metas_do_cont_reaj
                        if escopo_reaj.startswith("Todo o Contrato")
                        else ([meta_alvo_reaj] if meta_alvo_reaj else [])
                    )

                    for m in metas_para_calcular:
                        subs_m = [s for s in submetas_emp if s.get("meta_id") == m["id"]]
                        val_m = float(m["valor_meta"])
                        med_m = _medido_meta(m["id"], bms_emp)

                        if escopo_reaj == "Submeta Específica" and sub_alvo_reaj is not None:
                            val_s = float(sub_alvo_reaj["valor_submeta"])
                            med_s = _medido_submeta(sub_alvo_reaj["id"], bms_emp)
                            saldo_s = max(val_s - med_s, 0.0)
                            acresc_s = round(saldo_s * fator, 2)
                            novo_val_s = round(val_s + acresc_s, 2)
                            novo_val_m = round(val_m + acresc_s, 2)

                            updates_subs_reaj.append((sub_alvo_reaj["id"], novo_val_s))
                            updates_metas_reaj.append((m["id"], novo_val_m))

                            preview_linhas.append({
                                "Item": f"↳ [{sub_alvo_reaj.get('codigo_submeta') or 'S'}] {sub_alvo_reaj['descricao']}",
                                "Valor Atual (R$)": val_s,
                                "Já Medido (R$)": med_s,
                                "Saldo a Medir (R$)": saldo_s,
                                "Acréscimo Índice (R$)": acresc_s,
                                "Novo Valor Total (R$)": novo_val_s
                            })
                        elif subs_m:
                            acresc_total_m = 0.0
                            for s in subs_m:
                                val_s = float(s["valor_submeta"])
                                med_s = _medido_submeta(s["id"], bms_emp)
                                saldo_s = max(val_s - med_s, 0.0)
                                acresc_s = round(saldo_s * fator, 2)
                                novo_val_s = round(val_s + acresc_s, 2)
                                acresc_total_m += acresc_s

                                updates_subs_reaj.append((s["id"], novo_val_s))
                                preview_linhas.append({
                                    "Item": f"↳ [{m.get('codigo_meta') or 'M'}.{s.get('codigo_submeta') or 'S'}] {s['descricao']}",
                                    "Valor Atual (R$)": val_s,
                                    "Já Medido (R$)": med_s,
                                    "Saldo a Medir (R$)": saldo_s,
                                    "Acréscimo Índice (R$)": acresc_s,
                                    "Novo Valor Total (R$)": novo_val_s
                                })

                            soma_subs_m = sum(float(s["valor_submeta"]) for s in subs_m)
                            saldo_nao_detalhado = max(val_m - max(med_m, soma_subs_m), 0.0)
                            acresc_nao_det = round(saldo_nao_detalhado * fator, 2)
                            novo_val_m = round(val_m + acresc_total_m + acresc_nao_det, 2)
                            updates_metas_reaj.append((m["id"], novo_val_m))
                        else:
                            saldo_m = max(val_m - med_m, 0.0)
                            acresc_m = round(saldo_m * fator, 2)
                            novo_val_m = round(val_m + acresc_m, 2)
                            updates_metas_reaj.append((m["id"], novo_val_m))

                            preview_linhas.append({
                                "Item": f"🎯 [{m.get('codigo_meta') or 'M'}] {m['descricao']}",
                                "Valor Atual (R$)": val_m,
                                "Já Medido (R$)": med_m,
                                "Saldo a Medir (R$)": saldo_m,
                                "Acréscimo Índice (R$)": acresc_m,
                                "Novo Valor Total (R$)": novo_val_m
                            })

                    if preview_linhas:
                        df_prev = pd.DataFrame(preview_linhas)
                        saldo_base_total = float(df_prev["Saldo a Medir (R$)"].sum())
                        acrescimo_total = round(float(df_prev["Acréscimo Índice (R$)"].sum()), 2)
                        novo_total_itens = round(float(df_prev["Novo Valor Total (R$)"].sum()), 2)

                        rk1, rk2, rk3 = st.columns(3)
                        rk1.metric("Saldo Base de Cálculo", _fmt_moeda(saldo_base_total))
                        rk2.metric("Impacto do Reajuste", _fmt_moeda(acrescimo_total), f"{indice_perc:+.4f}% sobre o saldo")
                        rk3.metric("Novo Valor dos Itens", _fmt_moeda(novo_total_itens))

                        st.dataframe(
                            df_prev,
                            use_container_width=True,
                            hide_index=True,
                            column_config={
                                "Valor Atual (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                                "Já Medido (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                                "Saldo a Medir (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                                "Acréscimo Índice (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                                "Novo Valor Total (R$)": st.column_config.NumberColumn(format="R$ %.2f")
                            }
                        )

                        val_contrato_atual = float(cont_reaj["valor_contrato"])
                        soma_metas_cont_atual = sum(float(m["valor_meta"]) for m in metas_do_cont_reaj)
                        novo_total_metas_cont = round(soma_metas_cont_atual + acrescimo_total, 2)
                        ultrapassa_contrato = novo_total_metas_cont > val_contrato_atual + 0.01

                        atualizar_teto_contrato = True
                        if ultrapassa_contrato:
                            atualizar_teto_contrato = st.checkbox(
                                f"Atualizar automaticamente o Valor do Contrato de {_fmt_moeda(val_contrato_atual)} "
                                f"para {_fmt_moeda(novo_total_metas_cont)} (Apostilamento de Reajuste)",
                                value=True
                            )

                        if st.button("✅ Aplicar Reajuste sobre o Saldo", type="primary"):
                            if abs(indice_perc) < 1e-6:
                                st.warning("Informe um percentual de índice diferente de **0%**.")
                            elif saldo_base_total <= 0.01:
                                st.warning("Os itens selecionados não possuem saldo a medir (100% já medidos).")
                            elif ultrapassa_contrato and not atualizar_teto_contrato:
                                st.error(
                                    f"Com o reajuste, a soma das metas ({_fmt_moeda(novo_total_metas_cont)}) ultrapassa "
                                    f"o valor do contrato ({_fmt_moeda(val_contrato_atual)}). Marque a opção acima ou edite o contrato."
                                )
                            else:
                                for s_id, novo_v_s in updates_subs_reaj:
                                    supabase.table("submetas").update({
                                        "valor_submeta": novo_v_s,
                                        "distribuicao_anual": None
                                    }).eq("id", s_id).execute()

                                for m_id, novo_v_m in updates_metas_reaj:
                                    supabase.table("metas").update({
                                        "valor_meta": novo_v_m,
                                        "distribuicao_anual": None
                                    }).eq("id", m_id).execute()

                                if ultrapassa_contrato and atualizar_teto_contrato:
                                    supabase.table("contratos").update({
                                        "valor_contrato": novo_total_metas_cont
                                    }).eq("id", cont_reaj["id"]).execute()

                                st.success(
                                    f"Reajuste de **{indice_perc:+.4f}%** aplicado com sucesso exclusivamente sobre o saldo! "
                                    f"Impacto financeiro: **{_fmt_moeda(acrescimo_total)}**."
                                )
                                st.rerun()
    else:
        renderizar_visao_geral()
