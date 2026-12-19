from datetime import date
import re
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from supabase import Client


def _fmt_moeda(valor: float) -> str:
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _fmt_qtd(valor: float | None, unidade: str | None = None) -> str:
    if valor is None or float(valor) <= 0:
        return "-"
    num_fmt = f"{float(valor):,.4f}".rstrip("0").rstrip(".").replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{num_fmt} {unidade}".strip() if unidade else num_fmt


def _fmt_data_br(iso_str: str | None) -> str:
    if not iso_str:
        return "-"
    try:
        return date.fromisoformat(str(iso_str)[:10]).strftime("%d/%m/%Y")
    except ValueError:
        return str(iso_str)


def _fmt_perc(valor: float) -> str:
    return f"{valor:,.2f}%".replace(",", "X").replace(".", ",").replace("X", ".")


def _fmt_moeda_curta(valor: float) -> str:
    sinal = "-" if valor < 0 else ""
    v = abs(float(valor))
    if v >= 1_000_000:
        num = f"{v / 1_000_000:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        return f"{sinal}R$ {num} mi"
    if v >= 1_000:
        num = f"{v / 1_000:,.1f}".replace(",", "X").replace(".", ",").replace("X", ".")
        return f"{sinal}R$ {num} mil"
    return _fmt_moeda(valor)


def _normalizar_numero_bm(valor) -> str:
    txt = re.sub(r"\s+", " ", str(valor or "").strip()).upper()
    return txt or "S/N"


def consolidar_bms_por_contrato(
    contratos_emp: list[dict],
    metas_emp: list[dict],
    submetas_emp: list[dict],
    bms_emp: list[dict],
) -> list[dict]:
    """Agrupa e totaliza boletins de medicao por (contrato_id, numero_bm)."""
    mapa_contratos = {c["id"]: c for c in contratos_emp if c.get("id")}
    mapa_metas = {m["id"]: m for m in metas_emp if m.get("id")}
    mapa_subs = {s["id"]: s for s in submetas_emp if s.get("id")}

    agrupado: dict[str, dict[str, list[dict]]] = {}
    for b in bms_emp:
        m_obj = mapa_metas.get(b.get("meta_id"))
        if m_obj is None and b.get("submeta_id"):
            s_obj = mapa_subs.get(b.get("submeta_id"))
            if s_obj:
                m_obj = mapa_metas.get(s_obj.get("meta_id"))
        cid = m_obj.get("contrato_id") if m_obj else None
        if not cid or cid not in mapa_contratos:
            cid = "__sem_contrato__"
        num_norm = _normalizar_numero_bm(b.get("numero_bm"))
        agrupado.setdefault(cid, {}).setdefault(num_norm, []).append(b)

    ordem_contratos = [c["id"] for c in contratos_emp if c.get("id")]
    if "__sem_contrato__" in agrupado:
        ordem_contratos.append("__sem_contrato__")

    resultado: list[dict] = []
    for cid in ordem_contratos:
        if cid == "__sem_contrato__":
            label = "Sem contrato vinculado"
            tipo_c = "-"
            num_c = "S/N"
            val_c = 0.0
        else:
            c = mapa_contratos[cid]
            tipo_c = c.get("tipo_contrato") or "Contrato"
            num_c = c.get("numero_contrato") or "S/N"
            label = f"{tipo_c} - {num_c}"
            val_c = round(float(c.get("valor_contrato") or 0.0), 2)

        bms_lista: list[dict] = []
        for num_norm, regs in agrupado.get(cid, {}).items():
            inits = sorted(str(r["periodo_inicio"])[:10] for r in regs if r.get("periodo_inicio"))
            fims = sorted(str(r["periodo_fim"])[:10] for r in regs if r.get("periodo_fim"))
            p_ini = inits[0] if inits else ""
            p_fim = fims[-1] if fims else ""
            pares = {
                (str(r.get("periodo_inicio") or "")[:10], str(r.get("periodo_fim") or "")[:10])
                for r in regs
            }
            if p_ini and p_fim:
                periodo_txt = f"{_fmt_data_br(p_ini)} a {_fmt_data_br(p_fim)}"
            elif p_ini or p_fim:
                periodo_txt = _fmt_data_br(p_ini or p_fim)
            else:
                periodo_txt = "-"

            val_bm = round(sum(float(r.get("valor_medido") or 0.0) for r in regs), 2)
            bms_lista.append({
                "numero_bm": num_norm,
                "periodo_inicio_iso": p_ini,
                "periodo_fim_iso": p_fim,
                "periodo": periodo_txt,
                "periodos_distintos": len(pares) > 1,
                "qtd_itens": len(regs),
                "valor_bm": val_bm,
            })

        bms_lista.sort(
            key=lambda x: (
                x["periodo_inicio_iso"] or "9999-12-31",
                tuple(int(n) for n in re.findall(r"\d+", x["numero_bm"])) or (999999,),
                x["numero_bm"],
            )
        )

        acum = 0.0
        sigs: dict[str, set[str]] = {}
        bms_periodos_div: list[str] = []

        for item in bms_lista:
            acum = round(acum + item["valor_bm"], 2)
            item["acumulado"] = acum
            item["perc_contrato"] = round((item["valor_bm"] / val_c) * 100.0, 4) if val_c > 0 else 0.0
            item["perc_acumulado"] = round((acum / val_c) * 100.0, 4) if val_c > 0 else 0.0
            item["saldo"] = round(val_c - acum, 2) if val_c > 0 else 0.0

            sig = re.sub(r"\d+", lambda m: str(int(m.group())), re.sub(r"[\s\-_]+", "", item["numero_bm"]))
            sigs.setdefault(sig, set()).add(item["numero_bm"])
            if item["periodos_distintos"]:
                bms_periodos_div.append(item["numero_bm"])

        alertas_bm: list[str] = []
        for variantes in sigs.values():
            if len(variantes) > 1:
                alertas_bm.append(
                    f"Possível variação de grafia no mesmo contrato: {', '.join(sorted(variantes))}. "
                    "Padronize em 'Editar ou Excluir Lançamento de BM' para consolidar numa única linha."
                )
        if bms_periodos_div:
            alertas_bm.append(
                f"Itens com períodos distintos no mesmo boletim: {', '.join(bms_periodos_div)} "
                "(exibido do menor início ao maior término)."
            )

        total_medido = round(acum, 2)
        perc_total = round((total_medido / val_c) * 100.0, 4) if val_c > 0 else 0.0
        saldo_contrato = round(val_c - total_medido, 2) if val_c > 0 else 0.0
        if val_c > 0 and total_medido > val_c + 0.01:
            alertas_bm.append(
                f"A soma dos BMs ultrapassa o valor contratado em {_fmt_moeda(total_medido - val_c)}."
            )

        resultado.append({
            "contrato_id": cid,
            "contrato_label": label,
            "tipo_contrato": tipo_c,
            "numero_contrato": num_c,
            "valor_contrato": val_c,
            "total_medido": total_medido,
            "perc_total": perc_total,
            "saldo_contrato": saldo_contrato,
            "qtd_bms": len(bms_lista),
            "qtd_lancamentos": sum(x["qtd_itens"] for x in bms_lista),
            "bms": bms_lista,
            "alertas_bm": alertas_bm,
        })

    return resultado


def criar_grafico_barras_bms_plotly(grupo_contrato: dict) -> go.Figure:
    bms = grupo_contrato.get("bms") or []
    tem_val_cont = float(grupo_contrato.get("valor_contrato") or 0.0) > 0
    xs = [b["numero_bm"] for b in bms]
    ys = [b["valor_bm"] for b in bms]

    if tem_val_cont and len(bms) <= 10:
        textos = [f"{_fmt_moeda_curta(b['valor_bm'])}<br>({_fmt_perc(b['perc_contrato'])})" for b in bms]
    else:
        textos = [_fmt_moeda_curta(b["valor_bm"]) for b in bms]

    customdata = [
        [
            b["periodo"],
            b["qtd_itens"],
            _fmt_moeda(b["valor_bm"]),
            _fmt_perc(b["perc_contrato"]) if tem_val_cont else "-",
            _fmt_moeda(b["acumulado"]),
            _fmt_perc(b["perc_acumulado"]) if tem_val_cont else "-",
            _fmt_moeda(b["saldo"]) if tem_val_cont else "-",
        ]
        for b in bms
    ]

    fig = go.Figure(
        data=[
            go.Bar(
                x=xs,
                y=ys,
                text=textos,
                textposition="outside",
                cliponaxis=False,
                marker_color="#3B82F6",
                customdata=customdata,
                hovertemplate=(
                    "<b>%{x}</b><br>"
                    "Período: %{customdata[0]}<br>"
                    "Itens lançados: %{customdata[1]}<br>"
                    "Valor do BM: %{customdata[2]}<br>"
                    "% do Contrato: %{customdata[3]}<br>"
                    "Acumulado: %{customdata[4]} (%{customdata[5]})<br>"
                    "Saldo do Contrato: %{customdata[6]}"
                    "<extra></extra>"
                ),
            )
        ]
    )
    max_y = max(ys) if ys else 0.0
    fig.update_layout(
        title=dict(text=f"Valor Medido por BM - {grupo_contrato['contrato_label']}", font=dict(size=14)),
        xaxis=dict(title="Boletim de Medição", type="category", categoryorder="array", categoryarray=xs),
        yaxis=dict(
            title="Valor do BM (R$)",
            tickprefix="R$ ",
            tickformat=",.0f",
            range=[0, max_y * 1.26] if max_y > 0 else None,
        ),
        separators=",.",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        margin=dict(l=20, r=20, t=55, b=40),
        height=370,
        bargap=0.35,
        showlegend=False,
    )
    return fig


def _medido_meta(meta_id: str, bms_emp: list[dict]) -> float:
    return sum(float(b["valor_medido"]) for b in bms_emp if b.get("meta_id") == meta_id)


def _medido_submeta(submeta_id: str, bms_emp: list[dict]) -> float:
    return sum(float(b["valor_medido"]) for b in bms_emp if b.get("submeta_id") == submeta_id)


def _qtd_medida_item(item: dict, bms_emp: list[dict], eh_submeta: bool) -> float:
    pu = float(item.get("preco_unitario") or 0.0)
    total_qtd = 0.0
    for b in bms_emp:
        corresponde = (b.get("submeta_id") == item["id"]) if eh_submeta else (b.get("meta_id") == item["id"])
        if corresponde:
            if b.get("quantidade_medida") is not None:
                total_qtd += float(b["quantidade_medida"])
            elif pu > 0:
                total_qtd += float(b["valor_medido"]) / pu
    return round(total_qtd, 4)


def _alocado_no_contrato(
    contrato_id: str,
    metas_emp: list[dict],
    submetas_emp: list[dict],
    ignorar_submeta_id: str | None = None
) -> float:
    total = 0.0
    for m in metas_emp:
        if m.get("contrato_id") != contrato_id:
            continue
        subs_m = [s for s in submetas_emp if s.get("meta_id") == m["id"]]
        if subs_m:
            total += sum(float(s.get("valor_submeta") or 0.0) for s in subs_m if s["id"] != ignorar_submeta_id)
        else:
            total += float(m.get("valor_meta") or 0.0)
    return round(total, 2)


def _recalcular_meta(supabase: Client, meta_id: str, usuario_email: str = "") -> dict | None:
    resp_s = supabase.table("submetas").select("valor_submeta, data_inicio, data_fim").eq("meta_id", meta_id).execute()
    subs = resp_s.data or []
    resp_m = supabase.table("metas").select("valor_meta, data_inicio, data_fim").eq("id", meta_id).execute()
    m_atual = (resp_m.data or [None])[0]
    if not m_atual:
        return None

    if subs:
        novo_valor = round(sum(float(s.get("valor_submeta") or 0.0) for s in subs), 2)
        inits = [str(s["data_inicio"])[:10] for s in subs if s.get("data_inicio")]
        fims = [str(s["data_fim"])[:10] for s in subs if s.get("data_fim")]
        nova_ini = min(inits) if inits else str(m_atual.get("data_inicio") or date.today().isoformat())[:10]
        nova_fim = max(fims) if fims else str(m_atual.get("data_fim") or date.today().isoformat())[:10]
    else:
        novo_valor = 0.0
        nova_ini = str(m_atual.get("data_inicio") or date.today().isoformat())[:10]
        nova_fim = str(m_atual.get("data_fim") or date.today().isoformat())[:10]

    payload = {
        "valor_meta": novo_valor,
        "data_inicio": nova_ini,
        "data_fim": nova_fim,
        "atualizado_por": usuario_email,
    }
    valor_mudou = abs(float(m_atual.get("valor_meta") or 0.0) - novo_valor) > 0.01
    datas_mudaram = (
        str(m_atual.get("data_inicio") or "")[:10] != nova_ini
        or str(m_atual.get("data_fim") or "")[:10] != nova_fim
    )
    if valor_mudou or datas_mudaram:
        payload["distribuicao_anual"] = None

    supabase.table("metas").update(payload).eq("id", meta_id).execute()
    return payload


def renderizar_modulo_medicoes(
    supabase: Client,
    empreendimentos: list[dict],
    contratos: list[dict],
    perfil_usuario: str = "consulta",
    empreendimentos_permitidos: list[str] | None = None,
    usuario_email: str = ""
):
    st.title("📐 Metas, Submetas & Medições")

    if not empreendimentos:
        st.info("Cadastre primeiro um empreendimento na aba **Empreendimentos & Contratos**.")
        return

    opcoes_emp = {
        f"{e.get('numero_transferegov') or 'Sem Transferegov'} - {e['descricao']}": e
        for e in empreendimentos
    }
    emp_atual = opcoes_emp[st.selectbox("Selecione o Empreendimento:", list(opcoes_emp.keys()))]

    set_perm = set(empreendimentos_permitidos or [])
    pode_editar_atual = (perfil_usuario == "master") or (
        perfil_usuario == "editor" and emp_atual["id"] in set_perm
    )

    if not pode_editar_atual:
        st.info("👁️ **Somente Consulta neste empreendimento:** você pode visualizar toda a EAP e os boletins, mas a edição está restrita às obras sob sua responsabilidade.")

    contratos_emp = [c for c in contratos if c["empreendimento_id"] == emp_atual["id"]]
    if not contratos_emp:
        st.warning("Este empreendimento ainda não possui contratos vinculados. Vincule um contrato primeiro.")
        return

    todas_metas = supabase.table("metas").select("*").order("codigo_meta").execute().data or []
    todas_submetas = supabase.table("submetas").select("*").order("codigo_submeta").execute().data or []
    todos_bms = supabase.table("boletins_medicao").select("*").order("periodo_fim").execute().data or []

    ids_contratos_emp = {c["id"] for c in contratos_emp}
    metas_emp = [m for m in todas_metas if m.get("contrato_id") in ids_contratos_emp]
    ids_metas_emp = {m["id"] for m in metas_emp}
    submetas_emp = [s for s in todas_submetas if s.get("meta_id") in ids_metas_emp]
    bms_emp = [b for b in todos_bms if b.get("meta_id") in ids_metas_emp]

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

    def renderizar_visao_geral():
        st.subheader("Estrutura Analítica (Metas e Submetas)")
        if not metas_emp:
            st.info("Nenhuma meta cadastrada para este empreendimento ainda.")
        else:
            metas_divergentes = []
            for _m_chk in metas_emp:
                _subs_chk = [s for s in submetas_emp if s.get("meta_id") == _m_chk["id"]]
                if _subs_chk:
                    _soma_chk = round(sum(float(s.get("valor_submeta") or 0.0) for s in _subs_chk), 2)
                    _inits = [str(s["data_inicio"])[:10] for s in _subs_chk if s.get("data_inicio")]
                    _fims = [str(s["data_fim"])[:10] for s in _subs_chk if s.get("data_fim")]
                    _ini_chk = min(_inits) if _inits else str(_m_chk.get("data_inicio") or "")[:10]
                    _fim_chk = max(_fims) if _fims else str(_m_chk.get("data_fim") or "")[:10]
                    if (
                        abs(float(_m_chk.get("valor_meta") or 0.0) - _soma_chk) > 0.01
                        or str(_m_chk.get("data_inicio") or "")[:10] != _ini_chk
                        or str(_m_chk.get("data_fim") or "")[:10] != _fim_chk
                    ):
                        metas_divergentes.append(_m_chk)
            if metas_divergentes and pode_editar_atual:
                st.warning(
                    f"⚠️ {len(metas_divergentes)} meta(s) com valor ou período diferente das suas submetas. "
                    "Clique abaixo para sincronizar (metas alteradas terão a distribuição anual da Curva S reiniciada)."
                )
                if st.button("🔄 Sincronizar Metas com suas Submetas", key="btn_sync_metas_eap"):
                    for _m_sync in metas_divergentes:
                        _recalcular_meta(supabase, _m_sync["id"], usuario_email)
                    st.success("Metas sincronizadas com sucesso!")
                    st.rerun()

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
                    "Unid.": m.get("unidade") or "-",
                    "Qtd.": _fmt_qtd(m.get("quantidade")),
                    "Preço Unit. (R$)": float(m["preco_unitario"]) if m.get("preco_unitario") else None,
                    "Valor Total (R$)": val_meta,
                    "Valor Medido (R$)": medido_meta,
                    "Saldo a Medir (R$)": saldo_meta,
                    "Execução (%)": perc_meta,
                    "Contrato": mapa_contratos.get(m["contrato_id"], "-"),
                    "Período": f"{m['data_inicio']} a {m['data_fim']}" if (subs_da_meta or val_meta > 0) else "Aguardando submetas"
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
                        "Unid.": s.get("unidade") or "-",
                        "Qtd.": _fmt_qtd(s.get("quantidade")),
                        "Preço Unit. (R$)": float(s["preco_unitario"]) if s.get("preco_unitario") else None,
                        "Valor Total (R$)": val_sub,
                        "Valor Medido (R$)": medido_sub,
                        "Saldo a Medir (R$)": saldo_sub,
                        "Execução (%)": perc_sub,
                        "Contrato": mapa_contratos.get(m["contrato_id"], "-"),
                        "Período": f"{s['data_inicio']} a {s['data_fim']}"
                    })

            st.dataframe(
                pd.DataFrame(linhas_eap),
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Preço Unit. (R$)": st.column_config.NumberColumn(format="R$ %.4f"),
                    "Valor Total (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                    "Valor Medido (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                    "Saldo a Medir (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                    "Execução (%)": st.column_config.NumberColumn(format="%.2f%%")
                }
            )

        st.subheader("Resumo de Boletins de Medição por Contrato")
        grupos_bms = consolidar_bms_por_contrato(contratos_emp, metas_emp, submetas_emp, bms_emp)

        if not bms_emp:
            st.info("Nenhum boletim de medição lançado até o momento.")
        else:
            grupos_exibir = grupos_bms
            if len(grupos_bms) > 1:
                mapa_filtro_g = {"Todos os contratos": None}
                for _g in grupos_bms:
                    mapa_filtro_g[_g["contrato_label"]] = _g["contrato_id"]
                escolha_g = st.selectbox(
                    "Filtrar resumo de BMs por contrato:",
                    list(mapa_filtro_g.keys()),
                    key=f"filtro_resumo_bm_cont_{emp_atual['id']}",
                )
                cid_filtro = mapa_filtro_g[escolha_g]
                if cid_filtro is not None:
                    grupos_exibir = [_g for _g in grupos_bms if _g["contrato_id"] == cid_filtro]

            for g in grupos_exibir:
                tem_vc = g["valor_contrato"] > 0
                st.markdown(f"#### {g['contrato_label']}")
                bk1, bk2, bk3, bk4 = st.columns(4)
                bk1.metric("Valor do Contrato", _fmt_moeda(g["valor_contrato"]) if tem_vc else "-")
                bk2.metric(
                    "Total Medido",
                    _fmt_moeda(g["total_medido"]),
                    f"{g['perc_total']:.2f}% do contrato" if tem_vc else None,
                )
                bk3.metric("Saldo a Medir", _fmt_moeda(g["saldo_contrato"]) if tem_vc else "-")
                bk4.metric("Boletins (BMs)", f"{g['qtd_bms']} BM(s)", f"{g['qtd_lancamentos']} item(ns)")

                for alerta_g in g["alertas_bm"]:
                    st.warning(alerta_g)

                if not g["bms"]:
                    st.info("Nenhum boletim de medição lançado para este contrato.")
                else:
                    linhas_res = [
                        {
                            "Nº BM": b["numero_bm"],
                            "Período": b["periodo"],
                            "Itens": b["qtd_itens"],
                            "Valor do BM (R$)": b["valor_bm"],
                            "% do Contrato": b["perc_contrato"] if tem_vc else None,
                            "Acumulado (R$)": b["acumulado"],
                            "% Acumulado": b["perc_acumulado"] if tem_vc else None,
                            "Saldo (R$)": b["saldo"] if tem_vc else None,
                        }
                        for b in g["bms"]
                    ]
                    st.dataframe(
                        pd.DataFrame(linhas_res),
                        use_container_width=True,
                        hide_index=True,
                        column_config={
                            "Itens": st.column_config.NumberColumn(format="%d"),
                            "Valor do BM (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                            "% do Contrato": st.column_config.NumberColumn(format="%.2f%%"),
                            "Acumulado (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                            "% Acumulado": st.column_config.NumberColumn(format="%.2f%%"),
                            "Saldo (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                        },
                    )
                    st.plotly_chart(
                        criar_grafico_barras_bms_plotly(g),
                        use_container_width=True,
                        key=f"chart_bm_med_{emp_atual['id']}_{g['contrato_id']}",
                    )

            with st.expander(f"📋 Ver detalhamento linha a linha dos lançamentos ({len(bms_emp)} registro(s))", expanded=False):
                mapa_cont_det = {c["id"]: f"{c['tipo_contrato']} - {c.get('numero_contrato') or 'S/N'}" for c in contratos_emp}
                mapa_metas_obj = {m["id"]: m for m in metas_emp}
                mapa_metas_nome = {m["id"]: f"{m.get('codigo_meta') or ''} - {m['descricao']}".strip(" -") for m in metas_emp}
                mapa_subs_nome = {s["id"]: f"{s.get('codigo_submeta') or ''} - {s['descricao']}".strip(" -") for s in submetas_emp}
                mapa_subs_unid = {s["id"]: s.get("unidade") for s in submetas_emp}
                mapa_metas_unid = {m["id"]: m.get("unidade") for m in metas_emp}

                linhas_bm = []
                for b in bms_emp:
                    m_obj = mapa_metas_obj.get(b.get("meta_id"))
                    cont_txt = mapa_cont_det.get(m_obj.get("contrato_id"), "Sem contrato vinculado") if m_obj else "Sem contrato vinculado"
                    unid_b = mapa_subs_unid.get(b.get("submeta_id")) if b.get("submeta_id") else mapa_metas_unid.get(b.get("meta_id"))
                    linhas_bm.append({
                        "Contrato": cont_txt,
                        "Nº BM": _normalizar_numero_bm(b.get("numero_bm")),
                        "Meta": mapa_metas_nome.get(b.get("meta_id"), "-"),
                        "Submeta": mapa_subs_nome.get(b.get("submeta_id"), "Direto na Meta"),
                        "Período": f"{_fmt_data_br(b.get('periodo_inicio'))} a {_fmt_data_br(b.get('periodo_fim'))}",
                        "Qtd. Medida": _fmt_qtd(b.get("quantidade_medida"), unid_b),
                        "Valor Medido (R$)": float(b["valor_medido"]),
                        "Percentual Item (%)": float(b["percentual_executado"]),
                    })

                st.dataframe(
                    pd.DataFrame(linhas_bm),
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "Valor Medido (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                        "Percentual Item (%)": st.column_config.NumberColumn(format="%.2f%%"),
                    },
                )

    if pode_editar_atual:
        aba_visao, aba_meta, aba_submeta, aba_bm, aba_editar, aba_desmembrar, aba_reajuste = st.tabs([
            "📊 Visão Geral", "🎯 Nova Meta", "🧩 Nova Submeta", "📝 Lançar Medição (BM)",
            "✏️ Editar Meta/Submeta", "✂️ Desmembrar Saldo", "📈 Reajuste por Índice"
        ])
        with aba_visao:
            renderizar_visao_geral()

        with aba_meta:
            opcoes_cont = {
                f"{c['tipo_contrato']} - {c.get('numero_contrato') or 'S/N'} ({_fmt_moeda(float(c['valor_contrato']))})": c
                for c in contratos_emp
            }
            cont_sel = opcoes_cont[st.selectbox("Contrato Vinculado *", list(opcoes_cont.keys()), key="sel_cont_nova_meta")]
            alocado_cont = _alocado_no_contrato(cont_sel["id"], metas_emp, submetas_emp)
            saldo_cont_alocar = max(float(cont_sel["valor_contrato"]) - alocado_cont, 0.0)
            st.caption(
                f"Valor do contrato: **{_fmt_moeda(float(cont_sel['valor_contrato']))}** | "
                f"Já alocado (submetas): **{_fmt_moeda(alocado_cont)}** | "
                f"Saldo disponível no contrato: **{_fmt_moeda(saldo_cont_alocar)}**"
            )

            st.subheader("Cadastrar Meta no Contrato")
            st.info(
                "💡 O **valor total**, a **data de início** e a **data de término** da meta serão preenchidos "
                "automaticamente pelas suas submetas (soma dos valores, menor data de início e maior data de término)."
            )
            mc1, mc2 = st.columns([1, 4])
            codigo_meta = mc1.text_input("Código", placeholder="Ex: 1 ou M1", key="nm_cod")
            descricao_meta = mc2.text_input("Descrição da Meta *", key="nm_desc")

            if st.button("Salvar Meta", type="primary", key="btn_salvar_meta"):
                if not descricao_meta.strip():
                    st.warning("Informe a **Descrição** da meta.")
                else:
                    hoje_iso = date.today().isoformat()
                    try:
                        supabase.table("metas").insert({
                            "contrato_id": cont_sel["id"],
                            "codigo_meta": codigo_meta.strip() or None,
                            "descricao": descricao_meta.strip(),
                            "unidade": None,
                            "quantidade": None,
                            "preco_unitario": None,
                            "data_inicio": hoje_iso,
                            "data_fim": hoje_iso,
                            "valor_meta": 0.0,
                            "criado_por": usuario_email,
                            "atualizado_por": usuario_email
                        }).execute()
                        st.success("Meta cadastrada! Agora adicione as submetas na aba **🧩 Nova Submeta** para compor o valor e o período automaticamente.")
                        st.rerun()
                    except Exception as exc:
                        st.error(
                            f"Não foi possível salvar a meta com valor inicial R$ 0,00 ({exc}). "
                            "Se houver restrição CHECK (valor_meta > 0) na tabela 'metas' no Supabase, altere para >= 0."
                        )

        with aba_submeta:
            if not metas_emp:
                st.info("Cadastre primeiro uma **Meta** antes de adicionar submetas.")
            else:
                opcoes_metas = {
                    f"{m.get('codigo_meta') or 'Meta'} - {m['descricao']} ({_fmt_moeda(float(m['valor_meta']))})": m
                    for m in metas_emp
                }
                meta_sel = opcoes_metas[st.selectbox("Meta Principal *", list(opcoes_metas.keys()), key="sel_meta_nova_sub")]
                cont_sel_sub = next((c for c in contratos_emp if c["id"] == meta_sel["contrato_id"]), None)
                soma_subs_exist = sum(float(s["valor_submeta"]) for s in submetas_emp if s.get("meta_id") == meta_sel["id"])
                alocado_cont_sub = _alocado_no_contrato(meta_sel["contrato_id"], metas_emp, submetas_emp)
                saldo_cont_sub = max(float(cont_sel_sub["valor_contrato"]) - alocado_cont_sub, 0.0) if cont_sel_sub else 0.0

                st.caption(
                    f"Valor atual da meta (soma das submetas): **{_fmt_moeda(soma_subs_exist)}** | "
                    f"Saldo disponível no contrato para novas submetas: **{_fmt_moeda(saldo_cont_sub)}**"
                )

                st.subheader("Detalhar Submeta")
                sc1, sc2 = st.columns([1, 4])
                codigo_sub = sc1.text_input("Código", placeholder="Ex: 1.1", key="ns_cod")
                descricao_sub = sc2.text_input("Descrição da Submeta *", key="ns_desc")

                sq1, sq2, sq3, sq4 = st.columns([1, 1.5, 1.8, 2])
                unid_sub = sq1.text_input("Unidade", placeholder="Ex: m², m³, un", key="ns_unid")
                qtd_sub = sq2.number_input("Quantidade", min_value=0.0, step=1.0, format="%.4f", key="ns_qtd")
                pu_sub = sq3.number_input("Preço Unitário (R$)", min_value=0.0, step=10.0, format="%.4f", key="ns_pu")

                usa_calc_sub = (qtd_sub > 0 and pu_sub > 0)
                if usa_calc_sub:
                    valor_sub = round(qtd_sub * pu_sub, 2)
                    sq4.metric("Valor Total (Qtd × Unit.)", _fmt_moeda(valor_sub))
                else:
                    valor_sub = sq4.number_input("Valor Total da Submeta (R$) *", min_value=0.0, step=1000.0, format="%.2f", key="ns_val_manual")

                ini_def_sub = date.fromisoformat(str(meta_sel["data_inicio"])[:10]) if meta_sel.get("data_inicio") else date.today()
                fim_def_sub = date.fromisoformat(str(meta_sel["data_fim"])[:10]) if meta_sel.get("data_fim") else date.today()
                sd1, sd2 = st.columns(2)
                inicio_sub = sd1.date_input("Data de Início *", value=ini_def_sub, format="DD/MM/YYYY", key="ns_ini")
                fim_sub = sd2.date_input("Data de Término *", value=fim_def_sub, format="DD/MM/YYYY", key="ns_fim")

                if st.button("Salvar Submeta", type="primary", key="btn_salvar_submeta"):
                    if not descricao_sub.strip() or valor_sub <= 0:
                        st.warning("Informe a **Descrição** e um **Valor Total** maior que zero.")
                    elif fim_sub < inicio_sub:
                        st.warning("A **Data de Término** não pode ser anterior à **Data de Início**.")
                    elif cont_sel_sub and valor_sub > saldo_cont_sub + 0.01:
                        st.error(f"O valor da submeta ultrapassa o saldo disponível no contrato ({_fmt_moeda(saldo_cont_sub)}).")
                    else:
                        supabase.table("submetas").insert({
                            "meta_id": meta_sel["id"],
                            "codigo_submeta": codigo_sub.strip() or None,
                            "descricao": descricao_sub.strip(),
                            "unidade": unid_sub.strip() or None,
                            "quantidade": round(qtd_sub, 4) if qtd_sub > 0 else None,
                            "preco_unitario": round(pu_sub, 4) if pu_sub > 0 else None,
                            "data_inicio": inicio_sub.isoformat(),
                            "data_fim": fim_sub.isoformat(),
                            "valor_submeta": round(valor_sub, 2),
                            "criado_por": usuario_email,
                            "atualizado_por": usuario_email
                        }).execute()
                        res_m = _recalcular_meta(supabase, meta_sel["id"], usuario_email)
                        if res_m:
                            st.success(f"Submeta cadastrada! Meta atualizada para **{_fmt_moeda(res_m['valor_meta'])}** ({res_m['data_inicio']} a {res_m['data_fim']}).")
                        else:
                            st.success("Submeta cadastrada com sucesso!")
                        st.rerun()

        with aba_bm:
            if not metas_emp:
                st.info("Cadastre primeiro uma **Meta** para lançar boletins de medição.")
            else:
                st.subheader("Registrar Boletim de Medição (BM)")
                opcoes_metas_bm = {f"{m.get('codigo_meta') or 'Meta'} - {m['descricao']}": m for m in metas_emp}
                meta_bm_sel = opcoes_metas_bm[st.selectbox("1. Selecione a Meta *", list(opcoes_metas_bm.keys()), key="sel_meta_bm")]

                subs_filtradas = [s for s in submetas_emp if s.get("meta_id") == meta_bm_sel["id"]]
                if subs_filtradas:
                    opcoes_subs_bm = {
                        f"{s.get('codigo_submeta') or 'Submeta'} - {s['descricao']} ({_fmt_moeda(float(s['valor_submeta']))})": s
                        for s in subs_filtradas
                    }
                    sub_bm_sel = opcoes_subs_bm[st.selectbox("2. Selecione a Submeta *", list(opcoes_subs_bm.keys()), key="sel_sub_bm")]
                    item_alvo = sub_bm_sel
                    valor_referencia = float(sub_bm_sel["valor_submeta"])
                    ja_medido_item = _medido_submeta(sub_bm_sel["id"], bms_emp)
                    eh_sub_bm = True
                else:
                    sub_bm_sel = None
                    item_alvo = meta_bm_sel
                    valor_referencia = float(meta_bm_sel["valor_meta"])
                    ja_medido_item = _medido_meta(meta_bm_sel["id"], bms_emp)
                    eh_sub_bm = False

                saldo_item = max(valor_referencia - ja_medido_item, 0.0)
                qtd_plan_item = float(item_alvo.get("quantidade") or 0.0)
                pu_item = float(item_alvo.get("preco_unitario") or 0.0)
                unid_item = item_alvo.get("unidade") or ""
                tem_unitario = (qtd_plan_item > 0 and pu_item > 0)

                bm_k1, bm_k2, bm_k3 = st.columns(3)
                bm_k1.metric("Valor Vigente do Item", _fmt_moeda(valor_referencia))
                bm_k2.metric("Já Medido", _fmt_moeda(ja_medido_item))
                bm_k3.metric("Saldo Disponível", _fmt_moeda(saldo_item))

                if tem_unitario:
                    qtd_ja_medida = _qtd_medida_item(item_alvo, bms_emp, eh_sub_bm)
                    saldo_qtd = max(round(qtd_plan_item - qtd_ja_medida, 4), 0.0)
                    st.caption(
                        f"Quantitativo: **{_fmt_qtd(qtd_plan_item, unid_item)}** | "
                        f"Já medido: **{_fmt_qtd(qtd_ja_medida, unid_item)}** | "
                        f"Saldo físico: **{_fmt_qtd(saldo_qtd, unid_item)}** | "
                        f"Preço Unitário: **{_fmt_moeda(pu_item)}**"
                    )
                    modo_bm = st.radio(
                        "Forma de lançamento:",
                        ["Por Quantidade Medida", "Por Valor Financeiro (R$)"],
                        horizontal=True,
                        key="radio_modo_bm"
                    )
                else:
                    modo_bm = "Por Valor Financeiro (R$)"

                bc1, bc2, bc3, bc4 = st.columns(4)
                numero_bm = bc1.text_input("Nº do Boletim (BM) *", placeholder="Ex: BM-01", key="bm_num")

                if tem_unitario and modo_bm == "Por Quantidade Medida":
                    qtd_medida_bm = bc2.number_input(f"Qtd. Medida ({unid_item or 'un'}) *", min_value=0.0, step=1.0, format="%.4f", key="bm_qtd_in")
                    valor_medido = round(qtd_medida_bm * pu_item, 2)
                    st.caption(f"Valor calculado do BM: **{_fmt_moeda(valor_medido)}**")
                else:
                    valor_medido = bc2.number_input("Valor Medido no Período (R$) *", min_value=0.0, step=1000.0, format="%.2f", key="bm_val_in")
                    qtd_medida_bm = round(valor_medido / pu_item, 4) if (tem_unitario and valor_medido > 0) else None

                periodo_inicio = bc3.date_input("Início do Período *", value=date.today(), format="DD/MM/YYYY", key="bm_ini")
                periodo_fim = bc4.date_input("Fim do Período *", value=date.today(), format="DD/MM/YYYY", key="bm_fim")

                if st.button("Registrar Boletim de Medição", type="primary", key="btn_salvar_bm"):
                    if not numero_bm.strip() or valor_medido <= 0:
                        st.warning("Informe o **Nº do Boletim** e uma quantidade/valor maior que zero.")
                    elif periodo_fim < periodo_inicio:
                        st.warning("O **Fim do Período** não pode ser anterior ao **Início**.")
                    elif valor_medido > saldo_item + 0.01:
                        st.error(f"O valor medido excede o saldo disponível do item ({_fmt_moeda(saldo_item)}).")
                    else:
                        percentual_calc = round((valor_medido / valor_referencia) * 100, 4) if valor_referencia > 0 else 0.0
                        supabase.table("boletins_medicao").insert({
                            "meta_id": meta_bm_sel["id"],
                            "submeta_id": sub_bm_sel["id"] if sub_bm_sel is not None else None,
                            "numero_bm": numero_bm.strip(),
                            "periodo_inicio": periodo_inicio.isoformat(),
                            "periodo_fim": periodo_fim.isoformat(),
                            "quantidade_medida": qtd_medida_bm if (qtd_medida_bm and qtd_medida_bm > 0) else None,
                            "valor_medido": valor_medido,
                            "percentual_executado": percentual_calc,
                            "criado_por": usuario_email,
                            "atualizado_por": usuario_email
                        }).execute()
                        st.success(f"Boletim **{numero_bm.strip()}** registrado ({percentual_calc:.2f}% do item)!")
                        st.rerun()

                if bms_emp:
                    st.divider()
                    st.subheader("Editar ou Excluir Lançamento de BM")
                    st.caption("Altere ou remova apenas o lançamento específico do boletim (sem excluir a meta ou submeta da EAP).")

                    _mapa_m_ger = {m["id"]: m for m in metas_emp}
                    _mapa_s_ger = {s["id"]: s for s in submetas_emp}

                    def _rotulo_bm(b: dict) -> str:
                        _m_obj = _mapa_m_ger.get(b.get("meta_id"), {})
                        _s_obj = _mapa_s_ger.get(b.get("submeta_id")) if b.get("submeta_id") else None
                        if _s_obj:
                            _cod = _s_obj.get("codigo_submeta") or "Submeta"
                            _desc = _s_obj.get("descricao", "")
                        else:
                            _cod = _m_obj.get("codigo_meta") or "Meta"
                            _desc = _m_obj.get("descricao", "")
                        _desc_curta = (_desc[:36] + "...") if len(_desc) > 39 else _desc
                        _unid = (_s_obj or _m_obj).get("unidade") or ""
                        _qtd_txt = _fmt_qtd(b.get("quantidade_medida"), _unid)
                        _val_txt = _fmt_moeda(float(b.get("valor_medido") or 0.0))
                        _id_curto = str(b.get("id", ""))[:8]
                        return f"{b.get('numero_bm') or 'S/N'} | {_cod} - {_desc_curta} | {_qtd_txt} | {_val_txt} | {b.get('periodo_inicio')} a {b.get('periodo_fim')} [#{_id_curto}]"

                    _bms_validos = [b for b in bms_emp if b.get("id")]
                    _nums_bm_disp = ["Todos"] + sorted({str(b.get("numero_bm") or "S/N") for b in _bms_validos})
                    _filtro_num_bm = st.selectbox("Filtrar por Nº do BM:", _nums_bm_disp, key="filtro_ger_bm_num")
                    _bms_filtrados = _bms_validos if _filtro_num_bm == "Todos" else [
                        b for b in _bms_validos if str(b.get("numero_bm") or "S/N") == _filtro_num_bm
                    ]

                    if not _bms_filtrados:
                        st.info("Nenhum lançamento encontrado para este filtro.")
                    else:
                        _opcoes_bm_ger = {_rotulo_bm(b): b for b in _bms_filtrados}
                        _bm_sel = _opcoes_bm_ger[
                            st.selectbox("Selecione o lançamento:", list(_opcoes_bm_ger.keys()), key="sel_bm_gerenciar")
                        ]
                        _bm_id = _bm_sel["id"]
                        _eh_sub_ger = bool(_bm_sel.get("submeta_id"))
                        _item_ger = (_mapa_s_ger.get(_bm_sel.get("submeta_id")) if _eh_sub_ger else _mapa_m_ger.get(_bm_sel.get("meta_id"))) or {}

                        _val_ref_ger = float(_item_ger.get("valor_submeta" if _eh_sub_ger else "valor_meta") or 0.0)
                        _outros_bms = [b for b in bms_emp if b.get("id") != _bm_id]
                        _med_outros = (
                            _medido_submeta(_item_ger["id"], _outros_bms)
                            if (_eh_sub_ger and _item_ger.get("id"))
                            else (_medido_meta(_item_ger["id"], _outros_bms) if _item_ger.get("id") else 0.0)
                        )
                        _teto_bm_ed = max(_val_ref_ger - _med_outros, 0.0)
                        _qtd_plan_ger = float(_item_ger.get("quantidade") or 0.0)
                        _pu_ger = float(_item_ger.get("preco_unitario") or 0.0)
                        _unid_ger = _item_ger.get("unidade") or ""
                        _tem_unit_ger = (_qtd_plan_ger > 0 and _pu_ger > 0)

                        _acao_bm = st.radio(
                            "Ação desejada:",
                            ["✏️ Editar lançamento", "🗑️ Excluir lançamento"],
                            horizontal=True,
                            key=f"radio_acao_bm_{_bm_id}"
                        )

                        if _acao_bm == "✏️ Editar lançamento":
                            st.caption(
                                f"Valor vigente do item: **{_fmt_moeda(_val_ref_ger)}** | "
                                f"Medido em outros BMs: **{_fmt_moeda(_med_outros)}** | "
                                f"Teto permitido para este lançamento: **{_fmt_moeda(_teto_bm_ed)}**"
                            )
                            _modo_ed_bm = "Por Valor Financeiro (R$)"
                            if _tem_unit_ger:
                                _modo_ed_bm = st.radio(
                                    "Forma de ajuste:",
                                    ["Por Quantidade Medida", "Por Valor Financeiro (R$)"],
                                    horizontal=True,
                                    key=f"radio_modo_ed_bm_{_bm_id}"
                                )

                            _ec1, _ec2, _ec3, _ec4 = st.columns(4)
                            _ed_num_bm = _ec1.text_input("Nº do Boletim (BM) *", value=str(_bm_sel.get("numero_bm") or ""), key=f"ed_bm_num_{_bm_id}")

                            if _tem_unit_ger and _modo_ed_bm == "Por Quantidade Medida":
                                _qtd_atual_bm = max(float(_bm_sel.get("quantidade_medida") or (float(_bm_sel.get("valor_medido") or 0.0) / _pu_ger)), 0.0)
                                _ed_qtd_bm = _ec2.number_input(
                                    f"Qtd. Medida ({_unid_ger or 'un'}) *",
                                    min_value=0.0,
                                    value=_qtd_atual_bm,
                                    step=1.0,
                                    format="%.4f",
                                    key=f"ed_bm_qtd_{_bm_id}"
                                )
                                _ed_val_bm = round(_ed_qtd_bm * _pu_ger, 2)
                                st.caption(f"Valor recalculado: **{_fmt_moeda(_ed_val_bm)}** (Preço Unit.: {_fmt_moeda(_pu_ger)})")
                            else:
                                _ed_val_bm = _ec2.number_input(
                                    "Valor Medido (R$) *",
                                    min_value=0.0,
                                    value=max(float(_bm_sel.get("valor_medido") or 0.0), 0.0),
                                    step=1000.0,
                                    format="%.2f",
                                    key=f"ed_bm_val_{_bm_id}"
                                )
                                _ed_qtd_bm = round(_ed_val_bm / _pu_ger, 4) if (_tem_unit_ger and _ed_val_bm > 0) else None

                            _ini_def = date.fromisoformat(str(_bm_sel["periodo_inicio"])[:10]) if _bm_sel.get("periodo_inicio") else date.today()
                            _fim_def = date.fromisoformat(str(_bm_sel["periodo_fim"])[:10]) if _bm_sel.get("periodo_fim") else date.today()
                            _ed_ini_bm = _ec3.date_input("Início do Período *", value=_ini_def, format="DD/MM/YYYY", key=f"ed_bm_ini_{_bm_id}")
                            _ed_fim_bm = _ec4.date_input("Fim do Período *", value=_fim_def, format="DD/MM/YYYY", key=f"ed_bm_fim_{_bm_id}")

                            if st.button("Salvar Alterações do Lançamento", type="primary", key=f"btn_salvar_ed_bm_{_bm_id}"):
                                if not _ed_num_bm.strip() or _ed_val_bm <= 0:
                                    st.warning("Informe o **Nº do Boletim** e uma quantidade/valor maior que zero.")
                                elif _ed_fim_bm < _ed_ini_bm:
                                    st.warning("O **Fim do Período** não pode ser anterior ao **Início**.")
                                elif _val_ref_ger > 0 and _ed_val_bm > _teto_bm_ed + 0.01:
                                    st.error(f"O valor ultrapassa o teto disponível do item ({_fmt_moeda(_teto_bm_ed)}).")
                                else:
                                    _perc_novo = round((_ed_val_bm / _val_ref_ger) * 100, 4) if _val_ref_ger > 0 else 0.0
                                    supabase.table("boletins_medicao").update({
                                        "numero_bm": _ed_num_bm.strip(),
                                        "periodo_inicio": _ed_ini_bm.isoformat(),
                                        "periodo_fim": _ed_fim_bm.isoformat(),
                                        "quantidade_medida": round(_ed_qtd_bm, 4) if (_ed_qtd_bm and _ed_qtd_bm > 0) else None,
                                        "valor_medido": _ed_val_bm,
                                        "percentual_executado": _perc_novo,
                                        "atualizado_por": usuario_email
                                    }).eq("id", _bm_id).execute()
                                    st.success(f"Lançamento do boletim **{_ed_num_bm.strip()}** atualizado ({_perc_novo:.2f}% do item)!")
                                    st.rerun()

                        else:
                            st.warning(
                                f"Esta ação removerá **apenas** este lançamento do boletim "
                                f"(**{_bm_sel.get('numero_bm')}** — {_fmt_moeda(float(_bm_sel.get('valor_medido') or 0.0))}). "
                                f"A meta/submeta na EAP e os demais lançamentos serão preservados."
                            )
                            _conf_del = st.checkbox(
                                "Confirmo que desejo excluir definitivamente este lançamento de medição.",
                                key=f"chk_del_bm_{_bm_id}"
                            )
                            if st.button("🗑️ Excluir Lançamento Selecionado", type="primary", disabled=not _conf_del, key=f"btn_del_bm_{_bm_id}"):
                                supabase.table("boletins_medicao").delete().eq("id", _bm_id).execute()
                                st.success("Lançamento excluído com sucesso! Os saldos, gráficos e o briefing já foram recalculados.")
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
                    m_ed = opcoes_m_ed[st.selectbox("Selecione a Meta:", list(opcoes_m_ed.keys()), key="sel_meta_editar")]

                    subs_da_meta = [s for s in submetas_emp if s.get("meta_id") == m_ed["id"]]
                    val_m_atual = float(m_ed["valor_meta"])
                    med_m_atual = _medido_meta(m_ed["id"], bms_emp)

                    if subs_da_meta or med_m_atual <= 0.01:
                        if subs_da_meta:
                            val_auto = round(sum(float(s.get("valor_submeta") or 0.0) for s in subs_da_meta), 2)
                            inits_m = [str(s["data_inicio"])[:10] for s in subs_da_meta if s.get("data_inicio")]
                            fims_m = [str(s["data_fim"])[:10] for s in subs_da_meta if s.get("data_fim")]
                            ini_txt = date.fromisoformat(min(inits_m)).strftime("%d/%m/%Y") if inits_m else "-"
                            fim_txt = date.fromisoformat(max(fims_m)).strftime("%d/%m/%Y") if fims_m else "-"
                            st.info("💡 Valor total e período desta meta são calculados automaticamente pelas suas submetas. Para alterá-los, edite a submeta correspondente.")
                        else:
                            val_auto = val_m_atual
                            ini_txt = "-"
                            fim_txt = "-"
                            st.info("💡 Esta meta ainda não possui submetas. O valor e as datas serão preenchidos automaticamente ao adicionar submetas.")

                        em1, em2, em3, em4 = st.columns(4)
                        em1.metric("Valor Total (Auto)", _fmt_moeda(val_auto))
                        em2.metric("Já Medido (BMs)", _fmt_moeda(med_m_atual))
                        em3.metric("Início (Auto)", ini_txt)
                        em4.metric("Término (Auto)", fim_txt)

                        ec1, ec2 = st.columns([1, 4])
                        ed_cod_m = ec1.text_input("Código", value=m_ed.get("codigo_meta") or "", key=f"ed_cod_m_{m_ed['id']}")
                        ed_desc_m = ec2.text_input("Descrição da Meta *", value=m_ed["descricao"], key=f"ed_desc_m_{m_ed['id']}")

                        if st.button("Salvar Alterações da Meta", type="primary", key=f"btn_ed_m_{m_ed['id']}"):
                            if not ed_desc_m.strip():
                                st.warning("Informe a **Descrição** da meta.")
                            else:
                                supabase.table("metas").update({
                                    "codigo_meta": ed_cod_m.strip() or None,
                                    "descricao": ed_desc_m.strip(),
                                    "atualizado_por": usuario_email
                                }).eq("id", m_ed["id"]).execute()
                                if subs_da_meta:
                                    _recalcular_meta(supabase, m_ed["id"], usuario_email)
                                st.success("Meta atualizada com sucesso!")
                                st.rerun()
                    else:
                        st.caption("Meta legada sem submetas e com BMs lançados diretamente: edição manual mantida.")
                        cont_da_meta = next((c for c in contratos_emp if c["id"] == m_ed["contrato_id"]), None)
                        total_outros_cont_m = sum(
                            (sum(float(s["valor_submeta"]) for s in submetas_emp if s.get("meta_id") == m["id"])
                             if any(s.get("meta_id") == m["id"] for s in submetas_emp) else float(m["valor_meta"]))
                            for m in metas_emp
                            if m.get("contrato_id") == m_ed["contrato_id"] and m["id"] != m_ed["id"]
                        )
                        teto_m = (float(cont_da_meta["valor_contrato"]) - total_outros_cont_m) if cont_da_meta else val_m_atual

                        em1, em2, em3 = st.columns(3)
                        em1.metric("Valor Atual", _fmt_moeda(val_m_atual))
                        em2.metric("Já Medido (BMs)", _fmt_moeda(med_m_atual))
                        em3.metric("Teto no Contrato", _fmt_moeda(max(teto_m, val_m_atual)))

                        ec1, ec2 = st.columns([1, 4])
                        ed_cod_m = ec1.text_input("Código", value=m_ed.get("codigo_meta") or "", key=f"ed_cod_m_{m_ed['id']}")
                        ed_desc_m = ec2.text_input("Descrição da Meta *", value=m_ed["descricao"], key=f"ed_desc_m_{m_ed['id']}")

                        eq1, eq2, eq3, eq4 = st.columns([1, 1.5, 1.8, 2])
                        ed_unid_m = eq1.text_input("Unidade", value=m_ed.get("unidade") or "", key=f"ed_unid_m_{m_ed['id']}")
                        ed_qtd_m = eq2.number_input("Quantidade", min_value=0.0, value=float(m_ed.get("quantidade") or 0.0), step=1.0, format="%.4f", key=f"ed_qtd_m_{m_ed['id']}")
                        ed_pu_m = eq3.number_input("Preço Unitário (R$)", min_value=0.0, value=float(m_ed.get("preco_unitario") or 0.0), step=10.0, format="%.4f", key=f"ed_pu_m_{m_ed['id']}")

                        if ed_qtd_m > 0 and ed_pu_m > 0:
                            ed_val_m = round(ed_qtd_m * ed_pu_m, 2)
                            eq4.metric("Valor Total (Qtd × Unit.)", _fmt_moeda(ed_val_m))
                        else:
                            ed_val_m = eq4.number_input("Valor Total da Meta (R$) *", min_value=0.0, value=val_m_atual, step=1000.0, format="%.2f", key=f"ed_val_m_{m_ed['id']}")

                        ed_d1, ed_d2 = st.columns(2)
                        ed_ini_m = ed_d1.date_input("Data de Início *", value=date.fromisoformat(str(m_ed["data_inicio"])[:10]), format="DD/MM/YYYY", key=f"ed_ini_m_{m_ed['id']}")
                        ed_fim_m = ed_d2.date_input("Data de Término *", value=date.fromisoformat(str(m_ed["data_fim"])[:10]), format="DD/MM/YYYY", key=f"ed_fim_m_{m_ed['id']}")

                        if st.button("Salvar Alterações da Meta", type="primary", key=f"btn_ed_m_{m_ed['id']}"):
                            if not ed_desc_m.strip() or ed_val_m <= 0:
                                st.warning("Informe a **Descrição** e um **Valor Total** maior que zero.")
                            elif ed_fim_m < ed_ini_m:
                                st.warning("A **Data de Término** não pode ser anterior à **Data de Início**.")
                            elif ed_val_m < med_m_atual - 0.01:
                                st.error(f"O valor não pode ser inferior ao já medido ({_fmt_moeda(med_m_atual)}).")
                            elif ed_val_m > teto_m + 0.01:
                                st.error(f"O valor ultrapassa o teto disponível no contrato ({_fmt_moeda(teto_m)}).")
                            else:
                                payload_m = {
                                    "codigo_meta": ed_cod_m.strip() or None,
                                    "descricao": ed_desc_m.strip(),
                                    "unidade": ed_unid_m.strip() or None,
                                    "quantidade": round(ed_qtd_m, 4) if ed_qtd_m > 0 else None,
                                    "preco_unitario": round(ed_pu_m, 4) if ed_pu_m > 0 else None,
                                    "data_inicio": ed_ini_m.isoformat(),
                                    "data_fim": ed_fim_m.isoformat(),
                                    "valor_meta": round(ed_val_m, 2),
                                    "atualizado_por": usuario_email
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
                        metas_com_subs = [m for m in metas_emp if any(s.get("meta_id") == m["id"] for s in submetas_emp)]
                        opcoes_m_pai = {f"{m.get('codigo_meta') or 'Meta'} - {m['descricao']}": m for m in metas_com_subs}
                        m_pai = opcoes_m_pai[st.selectbox("1. Selecione a Meta Principal:", list(opcoes_m_pai.keys()), key="sel_mpai_ed_sub")]

                        subs_m_pai = [s for s in submetas_emp if s.get("meta_id") == m_pai["id"]]
                        opcoes_s_ed = {
                            f"{s.get('codigo_submeta') or 'Submeta'} - {s['descricao']} ({_fmt_moeda(float(s['valor_submeta']))})": s
                            for s in subs_m_pai
                        }
                        s_ed = opcoes_s_ed[st.selectbox("2. Selecione a Submeta:", list(opcoes_s_ed.keys()), key="sel_sub_editar")]

                        val_s_atual = float(s_ed["valor_submeta"])
                        med_s_atual = _medido_submeta(s_ed["id"], bms_emp)
                        cont_mpai = next((c for c in contratos_emp if c["id"] == m_pai["contrato_id"]), None)
                        total_outros_cont = _alocado_no_contrato(m_pai["contrato_id"], metas_emp, submetas_emp, ignorar_submeta_id=s_ed["id"])
                        teto_s_contrato = max(float(cont_mpai["valor_contrato"]) - total_outros_cont, 0.0) if cont_mpai else val_s_atual
                        folga_contrato = max(teto_s_contrato - val_s_atual, 0.0)

                        es1, es2, es3, es4 = st.columns(4)
                        es1.metric("Valor Atual Submeta", _fmt_moeda(val_s_atual))
                        es2.metric("Já Medido (BMs)", _fmt_moeda(med_s_atual))
                        es3.metric("Teto Máximo no Contrato", _fmt_moeda(teto_s_contrato))
                        es4.metric("Folga Livre no Contrato", _fmt_moeda(folga_contrato))

                        st.caption("Ao salvar, o valor total e o período (início mais cedo e término mais tarde) da Meta principal serão recalculados automaticamente.")

                        esc1, esc2 = st.columns([1, 4])
                        ed_cod_s = esc1.text_input("Código", value=s_ed.get("codigo_submeta") or "", key=f"ed_cod_s_{s_ed['id']}")
                        ed_desc_s = esc2.text_input("Descrição da Submeta *", value=s_ed["descricao"], key=f"ed_desc_s_{s_ed['id']}")

                        esq1, esq2, esq3, esq4 = st.columns([1, 1.5, 1.8, 2])
                        ed_unid_s = esq1.text_input("Unidade", value=s_ed.get("unidade") or "", key=f"ed_unid_s_{s_ed['id']}")
                        ed_qtd_s = esq2.number_input("Quantidade", min_value=0.0, value=float(s_ed.get("quantidade") or 0.0), step=1.0, format="%.4f", key=f"ed_qtd_s_{s_ed['id']}")
                        ed_pu_s = esq3.number_input("Preço Unitário (R$)", min_value=0.0, value=float(s_ed.get("preco_unitario") or 0.0), step=10.0, format="%.4f", key=f"ed_pu_s_{s_ed['id']}")

                        if ed_qtd_s > 0 and ed_pu_s > 0:
                            ed_val_s = round(ed_qtd_s * ed_pu_s, 2)
                            esq4.metric("Valor Total (Qtd × Unit.)", _fmt_moeda(ed_val_s))
                        else:
                            ed_val_s = esq4.number_input("Valor Total da Submeta (R$) *", min_value=0.0, value=val_s_atual, step=1000.0, format="%.2f", key=f"ed_val_s_{s_ed['id']}")

                        es_d1, es_d2 = st.columns(2)
                        ed_ini_s = es_d1.date_input("Data de Início *", value=date.fromisoformat(str(s_ed["data_inicio"])[:10]), format="DD/MM/YYYY", key=f"ed_ini_s_{s_ed['id']}")
                        ed_fim_s = es_d2.date_input("Data de Término *", value=date.fromisoformat(str(s_ed["data_fim"])[:10]), format="DD/MM/YYYY", key=f"ed_fim_s_{s_ed['id']}")

                        if st.button("Salvar Alterações da Submeta", type="primary", key=f"btn_ed_s_{s_ed['id']}"):
                            if not ed_desc_s.strip() or ed_val_s <= 0:
                                st.warning("Informe a **Descrição** e um **Valor Total** maior que zero.")
                            elif ed_fim_s < ed_ini_s:
                                st.warning("A **Data de Término** não pode ser anterior à **Data de Início**.")
                            elif ed_val_s < med_s_atual - 0.01:
                                st.error(f"O valor não pode ser menor que o já medido ({_fmt_moeda(med_s_atual)}).")
                            elif cont_mpai and ed_val_s > teto_s_contrato + 0.01:
                                st.error(f"O valor ultrapassa o teto disponível no contrato ({_fmt_moeda(teto_s_contrato)}).")
                            else:
                                payload_s = {
                                    "codigo_submeta": ed_cod_s.strip() or None,
                                    "descricao": ed_desc_s.strip(),
                                    "unidade": ed_unid_s.strip() or None,
                                    "quantidade": round(ed_qtd_s, 4) if ed_qtd_s > 0 else None,
                                    "preco_unitario": round(ed_pu_s, 4) if ed_pu_s > 0 else None,
                                    "data_inicio": ed_ini_s.isoformat(),
                                    "data_fim": ed_fim_s.isoformat(),
                                    "valor_submeta": round(ed_val_s, 2),
                                    "atualizado_por": usuario_email
                                }
                                if abs(ed_val_s - val_s_atual) > 0.01:
                                    payload_s["distribuicao_anual"] = None
                                supabase.table("submetas").update(payload_s).eq("id", s_ed["id"]).execute()
                                res_m = _recalcular_meta(supabase, m_pai["id"], usuario_email)
                                if res_m:
                                    st.success(f"Submeta atualizada! Meta recalculada para **{_fmt_moeda(res_m['valor_meta'])}** ({res_m['data_inicio']} a {res_m['data_fim']}).")
                                else:
                                    st.success("Submeta atualizada com sucesso!")
                                st.rerun()

        with aba_desmembrar:
            st.caption("Transfere parte do **saldo ainda não medido** de um item para criar um novo item, preservando os BMs históricos.")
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
                    m_orig = opcoes_m_desm[st.selectbox("Selecione a Meta de Origem:", list(opcoes_m_desm.keys()), key="sel_m_desm")]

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
                        st.warning("Esta meta não possui saldo livre direto para desmembrar.")
                    else:
                        with st.form(f"form_desm_meta_{m_orig['id']}", clear_on_submit=True):
                            dc1, dc2, dc3 = st.columns([1, 3, 2])
                            novo_cod_m = dc1.text_input("Código Nova Meta", placeholder="Ex: 2")
                            nova_desc_m = dc2.text_input("Descrição da Nova Meta *")
                            val_transferir_m = dc3.number_input("Valor a Desmembrar (R$) *", min_value=0.0, max_value=float(saldo_desm_m), step=1000.0, format="%.2f")

                            dd1, dd2 = st.columns(2)
                            nova_ini_m = dd1.date_input("Início *", value=date.fromisoformat(m_orig["data_inicio"]), format="DD/MM/YYYY")
                            nova_fim_m = dd2.date_input("Término *", value=date.fromisoformat(m_orig["data_fim"]), format="DD/MM/YYYY")

                            if st.form_submit_button("✂️ Confirmar Desmembramento da Meta", type="primary"):
                                if not nova_desc_m.strip() or val_transferir_m <= 0:
                                    st.warning("Informe a **Descrição** e um **Valor** maior que zero.")
                                elif nova_fim_m < nova_ini_m:
                                    st.warning("A **Data de Término** não pode ser anterior à **Data de Início**.")
                                elif val_transferir_m > saldo_desm_m + 0.01:
                                    st.error("O valor excede o saldo livre disponível.")
                                else:
                                    novo_val_orig = round(val_m_orig - val_transferir_m, 2)
                                    pu_m_o = float(m_orig.get("preco_unitario") or 0.0)
                                    upd_m_o = {"valor_meta": novo_val_orig, "distribuicao_anual": None, "atualizado_por": usuario_email}
                                    if pu_m_o > 0:
                                        upd_m_o["quantidade"] = round(novo_val_orig / pu_m_o, 4)
                                    supabase.table("metas").update(upd_m_o).eq("id", m_orig["id"]).execute()

                                    ins_m_n = {
                                        "contrato_id": m_orig["contrato_id"],
                                        "codigo_meta": novo_cod_m.strip() or None,
                                        "descricao": nova_desc_m.strip(),
                                        "data_inicio": nova_ini_m.isoformat(),
                                        "data_fim": nova_fim_m.isoformat(),
                                        "valor_meta": round(val_transferir_m, 2),
                                        "criado_por": usuario_email,
                                        "atualizado_por": usuario_email
                                    }
                                    if pu_m_o > 0:
                                        ins_m_n["unidade"] = m_orig.get("unidade")
                                        ins_m_n["preco_unitario"] = pu_m_o
                                        ins_m_n["quantidade"] = round(val_transferir_m / pu_m_o, 4)
                                    supabase.table("metas").insert(ins_m_n).execute()
                                    st.success("Meta desmembrada com sucesso!")
                                    st.rerun()
                else:
                    if not submetas_emp:
                        st.info("Nenhuma submeta cadastrada para desmembrar.")
                    else:
                        metas_com_subs = [m for m in metas_emp if any(s.get("meta_id") == m["id"] for s in submetas_emp)]
                        opcoes_mp_desm = {f"{m.get('codigo_meta') or 'Meta'} - {m['descricao']}": m for m in metas_com_subs}
                        mp_orig = opcoes_mp_desm[st.selectbox("1. Selecione a Meta:", list(opcoes_mp_desm.keys()), key="sel_mp_desm_sub")]

                        subs_mp = [s for s in submetas_emp if s.get("meta_id") == mp_orig["id"]]
                        opcoes_s_desm = {f"{s.get('codigo_submeta') or 'Submeta'} - {s['descricao']} ({_fmt_moeda(float(s['valor_submeta']))})": s for s in subs_mp}
                        s_orig = opcoes_s_desm[st.selectbox("2. Selecione a Submeta de Origem:", list(opcoes_s_desm.keys()), key="sel_s_desm")]

                        val_s_orig = float(s_orig["valor_submeta"])
                        med_s_orig = _medido_submeta(s_orig["id"], bms_emp)
                        saldo_desm_s = max(val_s_orig - med_s_orig, 0.0)

                        ds1, ds2, ds3 = st.columns(3)
                        ds1.metric("Valor Atual da Submeta", _fmt_moeda(val_s_orig))
                        ds2.metric("Já Medido (Preservado)", _fmt_moeda(med_s_orig))
                        ds3.metric("Saldo Disponível para Desmembrar", _fmt_moeda(saldo_desm_s))

                        if saldo_desm_s <= 0.01:
                            st.warning("Esta submeta já está 100% medida.")
                        else:
                            with st.form(f"form_desm_sub_{s_orig['id']}", clear_on_submit=True):
                                dsc1, dsc2, dsc3 = st.columns([1, 3, 2])
                                novo_cod_s = dsc1.text_input("Código Nova Submeta", placeholder="Ex: 1.2")
                                nova_desc_s = dsc2.text_input("Descrição da Nova Submeta *")
                                val_transferir_s = dsc3.number_input("Valor a Desmembrar (R$) *", min_value=0.0, max_value=float(saldo_desm_s), step=1000.0, format="%.2f")

                                dsd1, dsd2 = st.columns(2)
                                nova_ini_s = dsd1.date_input("Início *", value=date.fromisoformat(s_orig["data_inicio"]), format="DD/MM/YYYY")
                                nova_fim_s = dsd2.date_input("Término *", value=date.fromisoformat(s_orig["data_fim"]), format="DD/MM/YYYY")

                                if st.form_submit_button("✂️ Confirmar Desmembramento da Submeta", type="primary"):
                                    if not nova_desc_s.strip() or val_transferir_s <= 0:
                                        st.warning("Informe a **Descrição** e um **Valor** maior que zero.")
                                    elif nova_fim_s < nova_ini_s:
                                        st.warning("A **Data de Término** não pode ser anterior à **Data de Início**.")
                                    elif val_transferir_s > saldo_desm_s + 0.01:
                                        st.error("O valor excede o saldo disponível.")
                                    else:
                                        novo_val_s_orig = round(val_s_orig - val_transferir_s, 2)
                                        pu_s_o = float(s_orig.get("preco_unitario") or 0.0)
                                        upd_s_o = {"valor_submeta": novo_val_s_orig, "distribuicao_anual": None, "atualizado_por": usuario_email}
                                        if pu_s_o > 0:
                                            upd_s_o["quantidade"] = round(novo_val_s_orig / pu_s_o, 4)
                                        supabase.table("submetas").update(upd_s_o).eq("id", s_orig["id"]).execute()

                                        ins_s_n = {
                                            "meta_id": mp_orig["id"],
                                            "codigo_submeta": novo_cod_s.strip() or None,
                                            "descricao": nova_desc_s.strip(),
                                            "data_inicio": nova_ini_s.isoformat(),
                                            "data_fim": nova_fim_s.isoformat(),
                                            "valor_submeta": round(val_transferir_s, 2),
                                            "criado_por": usuario_email,
                                            "atualizado_por": usuario_email
                                        }
                                        if pu_s_o > 0:
                                            ins_s_n["unidade"] = s_orig.get("unidade")
                                            ins_s_n["preco_unitario"] = pu_s_o
                                            ins_s_n["quantidade"] = round(val_transferir_s / pu_s_o, 4)
                                        supabase.table("submetas").insert(ins_s_n).execute()
                                        _recalcular_meta(supabase, mp_orig["id"], usuario_email)
                                        st.success("Submeta desmembrada com sucesso!")
                                        st.rerun()

        with aba_reajuste:
            st.caption("Aplica o percentual de reajustamento **estritamente sobre o saldo a medir**, preservando os BMs já executados.")
            if not metas_emp:
                st.info("Cadastre primeiro metas e submetas para aplicar reajustes.")
            else:
                opcoes_cont_reaj = {
                    f"{c['tipo_contrato']} - {c.get('numero_contrato') or 'S/N'} ({_fmt_moeda(float(c['valor_contrato']))})": c
                    for c in contratos_emp
                }
                rc1, rc2, rc3 = st.columns([2, 2, 1.3])
                cont_reaj = opcoes_cont_reaj[rc1.selectbox("1. Contrato:", list(opcoes_cont_reaj.keys()), key="sel_cont_reajuste")]
                metas_do_cont_reaj = [m for m in metas_emp if m.get("contrato_id") == cont_reaj["id"]]

                if not metas_do_cont_reaj:
                    st.warning("Este contrato ainda não possui metas vinculadas.")
                else:
                    escopo_reaj = rc2.selectbox(
                        "2. Escopo de Aplicação:",
                        ["Todo o Contrato (todas as metas/submetas)", "Meta Específica", "Submeta Específica"],
                        key="sel_escopo_reajuste"
                    )
                    indice_perc = rc3.number_input("3. Índice (%):", min_value=-50.0, max_value=500.0, value=0.0, step=0.1, format="%.4f")

                    meta_alvo_reaj = None
                    sub_alvo_reaj = None

                    if escopo_reaj == "Meta Específica":
                        op_m_r = {f"{m.get('codigo_meta') or 'Meta'} - {m['descricao']}": m for m in metas_do_cont_reaj}
                        meta_alvo_reaj = op_m_r[st.selectbox("Selecione a Meta:", list(op_m_r.keys()), key="sel_meta_reajuste")]
                    elif escopo_reaj == "Submeta Específica":
                        subs_cont_reaj = [s for s in submetas_emp if s.get("meta_id") in {m["id"] for m in metas_do_cont_reaj}]
                        if not subs_cont_reaj:
                            st.warning("As metas deste contrato não possuem submetas detalhadas.")
                        else:
                            mapa_m_lookup = {m["id"]: m for m in metas_do_cont_reaj}
                            op_s_r = {f"[{mapa_m_lookup[s['meta_id']].get('codigo_meta') or 'M'} ↳ {s.get('codigo_submeta') or 'S'}] {s['descricao']}": s for s in subs_cont_reaj}
                            sub_alvo_reaj = op_s_r[st.selectbox("Selecione a Submeta:", list(op_s_r.keys()), key="sel_sub_reajuste")]
                            meta_alvo_reaj = mapa_m_lookup[sub_alvo_reaj["meta_id"]]

                    fator = indice_perc / 100.0
                    preview_linhas = []
                    updates_subs_reaj: list[tuple[dict, float]] = []
                    updates_metas_reaj: list[tuple[dict, float]] = []
                    metas_para_calcular = metas_do_cont_reaj if escopo_reaj.startswith("Todo o Contrato") else ([meta_alvo_reaj] if meta_alvo_reaj else [])

                    for m in metas_para_calcular:
                        subs_m = [s for s in submetas_emp if s.get("meta_id") == m["id"]]
                        val_m = float(m["valor_meta"])
                        med_m = _medido_meta(m["id"], bms_emp)

                        if escopo_reaj == "Submeta Específica" and sub_alvo_reaj is not None:
                            val_s = float(sub_alvo_reaj["valor_submeta"])
                            med_s = _medido_submeta(sub_alvo_reaj["id"], bms_emp)
                            saldo_s = max(val_s - med_s, 0.0)
                            acresc_s = round(saldo_s * fator, 2)
                            updates_subs_reaj.append((sub_alvo_reaj, round(val_s + acresc_s, 2)))
                            updates_metas_reaj.append((m, round(val_m + acresc_s, 2)))
                            preview_linhas.append({
                                "Item": f"↳ [{sub_alvo_reaj.get('codigo_submeta') or 'S'}] {sub_alvo_reaj['descricao']}",
                                "Valor Atual (R$)": val_s, "Já Medido (R$)": med_s, "Saldo a Medir (R$)": saldo_s,
                                "Acréscimo Índice (R$)": acresc_s, "Novo Valor Total (R$)": round(val_s + acresc_s, 2)
                            })
                        elif subs_m:
                            acresc_total_m = 0.0
                            for s in subs_m:
                                val_s = float(s["valor_submeta"])
                                med_s = _medido_submeta(s["id"], bms_emp)
                                saldo_s = max(val_s - med_s, 0.0)
                                acresc_s = round(saldo_s * fator, 2)
                                acresc_total_m += acresc_s
                                updates_subs_reaj.append((s, round(val_s + acresc_s, 2)))
                                preview_linhas.append({
                                    "Item": f"↳ [{m.get('codigo_meta') or 'M'}.{s.get('codigo_submeta') or 'S'}] {s['descricao']}",
                                    "Valor Atual (R$)": val_s, "Já Medido (R$)": med_s, "Saldo a Medir (R$)": saldo_s,
                                    "Acréscimo Índice (R$)": acresc_s, "Novo Valor Total (R$)": round(val_s + acresc_s, 2)
                                })
                            soma_subs_m = sum(float(s["valor_submeta"]) for s in subs_m)
                            saldo_nao_detalhado = max(val_m - max(med_m, soma_subs_m), 0.0)
                            acresc_nao_det = round(saldo_nao_detalhado * fator, 2)
                            updates_metas_reaj.append((m, round(val_m + acresc_total_m + acresc_nao_det, 2)))
                        else:
                            saldo_m = max(val_m - med_m, 0.0)
                            acresc_m = round(saldo_m * fator, 2)
                            updates_metas_reaj.append((m, round(val_m + acresc_m, 2)))
                            preview_linhas.append({
                                "Item": f"🎯 [{m.get('codigo_meta') or 'M'}] {m['descricao']}",
                                "Valor Atual (R$)": val_m, "Já Medido (R$)": med_m, "Saldo a Medir (R$)": saldo_m,
                                "Acréscimo Índice (R$)": acresc_m, "Novo Valor Total (R$)": round(val_m + acresc_m, 2)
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
                                f"Atualizar automaticamente o Valor do Contrato de {_fmt_moeda(val_contrato_atual)} para {_fmt_moeda(novo_total_metas_cont)} (Apostilamento)",
                                value=True
                            )

                        if st.button("✅ Aplicar Reajuste sobre o Saldo", type="primary"):
                            if abs(indice_perc) < 1e-6:
                                st.warning("Informe um percentual de índice diferente de **0%**.")
                            elif saldo_base_total <= 0.01:
                                st.warning("Os itens selecionados não possuem saldo a medir.")
                            elif ultrapassa_contrato and not atualizar_teto_contrato:
                                st.error("A soma das metas ultrapassa o valor do contrato.")
                            else:
                                for s_obj, novo_v_s in updates_subs_reaj:
                                    upd_s = {"valor_submeta": novo_v_s, "distribuicao_anual": None, "atualizado_por": usuario_email}
                                    qtd_s_r = float(s_obj.get("quantidade") or 0.0)
                                    if qtd_s_r > 0:
                                        upd_s["preco_unitario"] = round(novo_v_s / qtd_s_r, 4)
                                    supabase.table("submetas").update(upd_s).eq("id", s_obj["id"]).execute()

                                for m_obj, novo_v_m in updates_metas_reaj:
                                    upd_m = {"valor_meta": novo_v_m, "distribuicao_anual": None, "atualizado_por": usuario_email}
                                    qtd_m_r = float(m_obj.get("quantidade") or 0.0)
                                    if qtd_m_r > 0:
                                        upd_m["preco_unitario"] = round(novo_v_m / qtd_m_r, 4)
                                    supabase.table("metas").update(upd_m).eq("id", m_obj["id"]).execute()

                                for m_obj, _ in updates_metas_reaj:
                                    _subs_m_r = [s for s in submetas_emp if s.get("meta_id") == m_obj["id"]]
                                    if _subs_m_r:
                                        _soma_orig = sum(float(s["valor_submeta"]) for s in _subs_m_r)
                                        if abs(float(m_obj["valor_meta"]) - _soma_orig) <= 0.01:
                                            _recalcular_meta(supabase, m_obj["id"], usuario_email)

                                if ultrapassa_contrato and atualizar_teto_contrato:
                                    supabase.table("contratos").update({"valor_contrato": novo_total_metas_cont, "atualizado_por": usuario_email}).eq("id", cont_reaj["id"]).execute()
                                st.success(f"Reajuste de **{indice_perc:+.4f}%** aplicado sobre o saldo ({_fmt_moeda(acrescimo_total)})!")
                                st.rerun()
    else:
        renderizar_visao_geral()
