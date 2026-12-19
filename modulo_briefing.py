from datetime import date, datetime
from io import BytesIO
import pandas as pd
import streamlit as st
from supabase import Client
from fpdf import FPDF
from docx import Document
from docx.shared import Cm, Pt, RGBColor
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from modulo_medicoes import (
    _fmt_moeda_curta,
    _fmt_perc,
    _normalizar_numero_bm,
    consolidar_bms_por_contrato,
    criar_grafico_barras_bms_plotly,
)

_CHART_FIG_W = 7.4
_CHART_FIG_H = 3.0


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


def _pdf_txt(valor) -> str:
    if valor is None:
        return "-"
    s = (
        str(valor)
        .replace("\u2013", "-")
        .replace("\u2014", "-")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2018", "'")
        .replace("\u2019", "'")
    )
    return s.encode("latin-1", errors="ignore").decode("latin-1").strip() or "-"


def _gerar_png_grafico_bms(grupo_contrato: dict) -> bytes | None:
    bms = grupo_contrato.get("bms") or []
    if not bms:
        return None
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.ticker import FuncFormatter
    except ImportError:
        return None

    tem_val_cont = float(grupo_contrato.get("valor_contrato") or 0.0) > 0
    labels = [b["numero_bm"] for b in bms]
    vals = [float(b["valor_bm"]) for b in bms]
    x_pos = list(range(len(labels)))
    bar_w = 0.45 if len(labels) <= 2 else 0.62

    fig, ax = plt.subplots(figsize=(_CHART_FIG_W, _CHART_FIG_H), dpi=160)
    fig.patch.set_facecolor("#FFFFFF")
    ax.set_facecolor("#FFFFFF")

    barras = ax.bar(x_pos, vals, width=bar_w, color="#1B365D", edgecolor="#1B365D", zorder=3)
    ax.grid(axis="y", linestyle="--", linewidth=0.6, color="#CBD5E1", zorder=0)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#94A3B8")
    ax.spines["bottom"].set_color("#94A3B8")

    max_v = max(vals) if vals else 0.0
    mostrar_perc = tem_val_cont and len(labels) <= 8
    fator_topo = 1.30 if mostrar_perc else 1.22
    ax.set_ylim(0, max_v * fator_topo if max_v > 0 else 1.0)
    if len(labels) == 1:
        ax.set_xlim(-0.8, 0.8)

    ax.set_xticks(x_pos)
    rotacao = 25 if len(labels) > 8 else 0
    alinhamento = "right" if rotacao > 0 else "center"
    ax.set_xticklabels(labels, fontsize=7.5, color="#1E293B", rotation=rotacao, ha=alinhamento)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: _fmt_moeda_curta(v) if v > 0 else "R$ 0"))
    ax.tick_params(axis="y", labelsize=7.2, colors="#334155")

    ax.set_title(
        f"Valor Medido por BM - {grupo_contrato['contrato_label']}",
        fontsize=9.2,
        fontweight="bold",
        color="#1B365D",
        pad=10,
    )
    ax.set_ylabel("Valor do BM (R$)", fontsize=7.5, color="#334155")

    desloc = max_v * 0.025 if max_v > 0 else 0.02
    font_lbl = 6.2 if len(labels) > 9 else 6.8
    for bar, b in zip(barras, bms):
        altura = bar.get_height()
        txt = _fmt_moeda_curta(altura)
        if mostrar_perc:
            txt += f"\n({_fmt_perc(b['perc_contrato'])})"
        ax.text(
            bar.get_x() + bar.get_width() / 2.0,
            altura + desloc,
            txt,
            ha="center",
            va="bottom",
            fontsize=font_lbl,
            color="#0F172A",
            fontweight="bold",
        )

    fig.tight_layout(pad=1.0)
    buf = BytesIO()
    fig.savefig(buf, format="png", facecolor="#FFFFFF")
    plt.close(fig)
    return buf.getvalue()


def _calc_previsto_ate_hoje(metas_emp: list[dict], submetas_emp: list[dict], hoje: date) -> float:
    previsto_total = 0.0
    for m in metas_emp:
        subs_m = [s for s in submetas_emp if s.get("meta_id") == m["id"]]
        itens = subs_m if subs_m else [m]
        campo_val = "valor_submeta" if subs_m else "valor_meta"
        for it in itens:
            val = float(it.get(campo_val) or 0.0)
            try:
                d_ini = date.fromisoformat(str(it["data_inicio"])[:10])
                d_fim = date.fromisoformat(str(it["data_fim"])[:10])
            except Exception:
                continue
            if hoje < d_ini:
                continue
            elif hoje >= d_fim:
                previsto_total += val
            else:
                dias_tot = max((d_fim - d_ini).days + 1, 1)
                dias_dec = (hoje - d_ini).days + 1
                previsto_total += val * (dias_dec / dias_tot)
    return round(previsto_total, 2)


def _coletar_dados_briefing(
    supabase: Client,
    emp: dict,
    contratos: list[dict],
    usuario_email: str,
    notas_analista: str,
) -> dict:
    hoje = date.today()
    contratos_emp = [c for c in contratos if c.get("empreendimento_id") == emp["id"]]

    todas_metas = supabase.table("metas").select("*").order("codigo_meta").execute().data or []
    todas_submetas = supabase.table("submetas").select("*").order("codigo_submeta").execute().data or []
    todos_bms = supabase.table("boletins_medicao").select("*").order("periodo_fim").execute().data or []

    ids_cont = {c["id"] for c in contratos_emp}
    metas_emp = [m for m in todas_metas if m.get("contrato_id") in ids_cont]
    ids_metas = {m["id"] for m in metas_emp}
    submetas_emp = [s for s in todas_submetas if s.get("meta_id") in ids_metas]
    bms_emp = [b for b in todos_bms if b.get("meta_id") in ids_metas]

    total_contratado = sum(float(c.get("valor_contrato") or 0.0) for c in contratos_emp)
    total_metas = sum(float(m.get("valor_meta") or 0.0) for m in metas_emp)
    total_medido = sum(float(b.get("valor_medido") or 0.0) for b in bms_emp)
    saldo_executar = max(total_contratado - total_medido, 0.0)
    perc_exec = (total_medido / total_contratado * 100) if total_contratado > 0 else 0.0
    previsto_hoje = _calc_previsto_ate_hoje(metas_emp, submetas_emp, hoje)
    aderencia = (total_medido / previsto_hoje * 100) if previsto_hoje > 0 else (100.0 if total_medido > 0 else 0.0)

    linhas_contratos = []
    alertas = []
    if not contratos_emp:
        alertas.append("Empreendimento sem contratos vinculados no sistema.")

    for c in contratos_emp:
        val_c = float(c.get("valor_contrato") or 0.0)
        alocado_c = sum(float(m.get("valor_meta") or 0.0) for m in metas_emp if m.get("contrato_id") == c["id"])
        ini_c = c.get("data_inicio") or c.get("vigencia_inicio") or c.get("data_assinatura")
        fim_c = c.get("data_termino") or c.get("vigencia_fim") or c.get("data_fim")
        contratada = c.get("empresa_contratada") or c.get("contratada") or c.get("fornecedor") or "-"
        num_c = c.get("numero_contrato") or "S/N"

        if fim_c:
            try:
                d_fim_c = date.fromisoformat(str(fim_c)[:10])
                dias_rest = (d_fim_c - hoje).days
                if dias_rest < 0:
                    alertas.append(f"Contrato {num_c} ({c.get('tipo_contrato')}) com vigência expirada em {_fmt_data_br(fim_c)}.")
                elif dias_rest <= 60:
                    alertas.append(f"Contrato {num_c} ({c.get('tipo_contrato')}) vence em {dias_rest} dias ({_fmt_data_br(fim_c)}).")
            except ValueError:
                pass

        if val_c - alocado_c > 1.0:
            alertas.append(f"Contrato {num_c} possui {_fmt_moeda(val_c - alocado_c)} ainda não detalhado em metas.")

        linhas_contratos.append({
            "tipo": c.get("tipo_contrato") or "-",
            "numero": num_c,
            "contratada": contratada,
            "vigencia": f"{_fmt_data_br(ini_c)} a {_fmt_data_br(fim_c)}" if (ini_c or fim_c) else "-",
            "valor": val_c,
            "alocado": alocado_c,
        })

    linhas_eap = []
    for m in metas_emp:
        med_m = sum(float(b["valor_medido"]) for b in bms_emp if b.get("meta_id") == m["id"])
        val_m = float(m.get("valor_meta") or 0.0)
        saldo_m = max(val_m - med_m, 0.0)
        perc_m = (med_m / val_m * 100) if val_m > 0 else 0.0
        cod_m = m.get("codigo_meta") or "-"

        try:
            if date.fromisoformat(str(m["data_fim"])[:10]) < hoje and saldo_m > 1.0:
                alertas.append(f"Meta [{cod_m}] '{m['descricao']}' com prazo encerrado em {_fmt_data_br(m['data_fim'])} e saldo de {_fmt_moeda(saldo_m)}.")
        except Exception:
            pass

        linhas_eap.append({
            "nivel": "Meta",
            "codigo": cod_m,
            "descricao": m["descricao"],
            "qtd_unid": _fmt_qtd(m.get("quantidade"), m.get("unidade")),
            "valor": val_m,
            "medido": med_m,
            "saldo": saldo_m,
            "perc": perc_m,
            "periodo": f"{_fmt_data_br(m.get('data_inicio'))} a {_fmt_data_br(m.get('data_fim'))}",
        })

        for s in [sub for sub in submetas_emp if sub.get("meta_id") == m["id"]]:
            med_s = sum(float(b["valor_medido"]) for b in bms_emp if b.get("submeta_id") == s["id"])
            val_s = float(s.get("valor_submeta") or 0.0)
            saldo_s = max(val_s - med_s, 0.0)
            perc_s = (med_s / val_s * 100) if val_s > 0 else 0.0
            linhas_eap.append({
                "nivel": "Submeta",
                "codigo": s.get("codigo_submeta") or "-",
                "descricao": f"  > {s['descricao']}",
                "qtd_unid": _fmt_qtd(s.get("quantidade"), s.get("unidade")),
                "valor": val_s,
                "medido": med_s,
                "saldo": saldo_s,
                "perc": perc_s,
                "periodo": f"{_fmt_data_br(s.get('data_inicio'))} a {_fmt_data_br(s.get('data_fim'))}",
            })

    bms_por_contrato = consolidar_bms_por_contrato(contratos_emp, metas_emp, submetas_emp, bms_emp)

    mapa_cont_det = {c["id"]: f"{c.get('tipo_contrato') or 'Contrato'} - {c.get('numero_contrato') or 'S/N'}" for c in contratos_emp}
    mapa_m_obj = {m["id"]: m for m in metas_emp}
    mapa_m = {m["id"]: f"{m.get('codigo_meta') or ''} - {m['descricao']}".strip(" -") for m in metas_emp}
    mapa_s = {s["id"]: f"{s.get('codigo_submeta') or ''} - {s['descricao']}".strip(" -") for s in submetas_emp}
    mapa_s_unid = {s["id"]: s.get("unidade") for s in submetas_emp}
    mapa_m_unid = {m["id"]: m.get("unidade") for m in metas_emp}

    bms_detalhados = []
    for b in bms_emp:
        m_obj = mapa_m_obj.get(b.get("meta_id"))
        cont_txt = mapa_cont_det.get(m_obj.get("contrato_id"), "Sem contrato vinculado") if m_obj else "Sem contrato vinculado"
        unid_b = mapa_s_unid.get(b.get("submeta_id")) if b.get("submeta_id") else mapa_m_unid.get(b.get("meta_id"))
        alvo_bm = mapa_s.get(b.get("submeta_id")) or mapa_m.get(b.get("meta_id")) or "-"
        bms_detalhados.append({
            "contrato": cont_txt,
            "numero_bm": _normalizar_numero_bm(b.get("numero_bm")),
            "meta": mapa_m.get(b.get("meta_id"), "-"),
            "submeta": mapa_s.get(b.get("submeta_id"), "Direto na Meta"),
            "item": alvo_bm,
            "periodo": f"{_fmt_data_br(b.get('periodo_inicio'))} a {_fmt_data_br(b.get('periodo_fim'))}",
            "qtd_medida": _fmt_qtd(b.get("quantidade_medida"), unid_b),
            "valor": float(b.get("valor_medido") or 0.0),
            "perc": float(b.get("percentual_executado") or 0.0),
        })

    linhas_bms = list(reversed(bms_detalhados[-10:]))

    if bms_emp:
        ult = bms_emp[-1]
        alertas.insert(
            0,
            f"Última medição registrada: {ult.get('numero_bm')} (período até {_fmt_data_br(ult.get('periodo_fim'))}) no valor de {_fmt_moeda(float(ult.get('valor_medido') or 0.0))}.",
        )
    else:
        alertas.append("Nenhum Boletim de Medição (BM) lançado até o momento.")

    uf = emp.get("uf") or emp.get("estado") or ""
    mun = emp.get("municipio") or emp.get("cidade") or ""
    local_str = f"{mun}/{uf}".strip("/") if (mun or uf) else "-"
    lat = emp.get("latitude")
    lon = emp.get("longitude")
    coord_str = f"{lat}, {lon}" if (lat is not None and lon is not None) else "-"

    return {
        "emitido_em": datetime.now().strftime("%d/%m/%Y às %H:%M"),
        "usuario": usuario_email or "-",
        "instrumento": emp.get("numero_transferegov") or "Não informado",
        "descricao": emp.get("descricao") or "-",
        "situacao": emp.get("situacao") or emp.get("status") or "Não informada",
        "localizacao": local_str,
        "coordenadas": coord_str,
        "total_contratado": total_contratado,
        "total_metas": total_metas,
        "total_medido": total_medido,
        "saldo_executar": saldo_executar,
        "perc_exec": perc_exec,
        "previsto_hoje": previsto_hoje,
        "aderencia": aderencia,
        "contratos": linhas_contratos,
        "eap": linhas_eap,
        "bms": linhas_bms,
        "bms_por_contrato": bms_por_contrato,
        "bms_detalhados": bms_detalhados,
        "alertas": alertas,
        "notas": notas_analista.strip(),
    }


def _gerar_pdf_briefing(
    dados: dict,
    graficos_png: dict[str, bytes | None] | None = None,
    incluir_detalhado: bool = False,
) -> bytes:
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_margins(10, 12, 10)
    pdf.set_auto_page_break(auto=True, margin=14)
    pdf.add_page()

    # Cabeçalho institucional
    pdf.set_fill_color(27, 54, 93)
    pdf.rect(10, 10, 190, 20, style="F")
    pdf.set_xy(13, 13)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(184, 7, "BRIEFING EXECUTIVO DO EMPREENDIMENTO", new_x="LMARGIN", new_y="NEXT")
    pdf.set_x(13)
    pdf.set_font("Helvetica", "", 8.5)
    pdf.cell(
        184,
        5,
        _pdf_txt(f"Emitido em {dados['emitido_em']} | Responsável: {dados['usuario']}"),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.set_y(34)

    def _secao_titulo(titulo: str):
        pdf.ln(2)
        pdf.set_fill_color(235, 240, 248)
        pdf.set_text_color(27, 54, 93)
        pdf.set_font("Helvetica", "B", 9.5)
        pdf.cell(190, 6.5, f"  {_pdf_txt(titulo)}", fill=True, new_x="LMARGIN", new_y="NEXT")
        pdf.ln(1.5)
        pdf.set_text_color(30, 30, 30)

    # 1. Identificação
    _secao_titulo("1. IDENTIFICAÇÃO DO EMPREENDIMENTO")
    pdf.set_font("Helvetica", "", 8.5)
    with pdf.table(
        col_widths=(48, 142),
        first_row_as_headings=False,
        borders_layout="HORIZONTAL_LINES",
        line_height=5,
        padding=1.5,
    ) as tbl:
        for k, v in [
            ("Instrumento / Transferegov:", dados["instrumento"]),
            ("Objeto da Obra:", dados["descricao"]),
            ("Localização / Coordenadas:", f"{dados['localizacao']}  (Coord.: {dados['coordenadas']})"),
            ("Situação Atual:", dados["situacao"]),
        ]:
            row = tbl.row()
            pdf.set_font("Helvetica", "B", 8.5)
            row.cell(_pdf_txt(k))
            pdf.set_font("Helvetica", "", 8.5)
            row.cell(_pdf_txt(v))

    # 2. Resumo Financeiro e Desempenho
    _secao_titulo("2. INDICADORES FÍSICO-FINANCEIROS CONSOLIDADOS")
    pdf.set_font("Helvetica", "", 8.5)
    with pdf.table(
        col_widths=(63.3, 63.3, 63.4),
        first_row_as_headings=False,
        borders_layout="ALL",
        line_height=5,
        padding=2,
    ) as tbl_kpi:
        r1 = tbl_kpi.row()
        r1.cell(_pdf_txt(f"Valor Global Contratado\n{_fmt_moeda(dados['total_contratado'])}"))
        r1.cell(_pdf_txt(f"Total Planejado (Metas)\n{_fmt_moeda(dados['total_metas'])}"))
        r1.cell(_pdf_txt(f"Total Medido Acumulado\n{_fmt_moeda(dados['total_medido'])} ({dados['perc_exec']:.2f}%)"))
        r2 = tbl_kpi.row()
        r2.cell(_pdf_txt(f"Saldo Financeiro a Executar\n{_fmt_moeda(dados['saldo_executar'])}"))
        r2.cell(_pdf_txt(f"Previsto até Hoje (Cronograma)\n{_fmt_moeda(dados['previsto_hoje'])}"))
        r2.cell(_pdf_txt(f"Aderência (Realizado / Previsto)\n{dados['aderencia']:.1f}%"))

    # 3. Contratos
    _secao_titulo("3. CONTRATOS VINCULADOS")
    if not dados["contratos"]:
        pdf.set_font("Helvetica", "I", 8.5)
        pdf.cell(190, 5, "Nenhum contrato vinculado.", new_x="LMARGIN", new_y="NEXT")
    else:
        pdf.set_font("Helvetica", "", 8)
        with pdf.table(
            col_widths=(28, 30, 52, 42, 38),
            headings_style=None,
            borders_layout="ALL",
            line_height=4.8,
            padding=1.5,
        ) as tbl_c:
            hdr = tbl_c.row()
            for h in ["Tipo", "Nº Contrato", "Contratada", "Vigência", "Valor (R$)"]:
                hdr.cell(_pdf_txt(h))
            for c in dados["contratos"]:
                row = tbl_c.row()
                row.cell(_pdf_txt(c["tipo"]))
                row.cell(_pdf_txt(c["numero"]))
                row.cell(_pdf_txt(c["contratada"]))
                row.cell(_pdf_txt(c["vigencia"]))
                row.cell(_pdf_txt(_fmt_moeda(c["valor"])))

    # 4. EAP
    _secao_titulo("4. SÍNTESE DA ESTRUTURA ANALÍTICA (METAS E SUBMETAS)")
    if not dados["eap"]:
        pdf.set_font("Helvetica", "I", 8.5)
        pdf.cell(190, 5, "Nenhuma meta cadastrada.", new_x="LMARGIN", new_y="NEXT")
    else:
        pdf.set_font("Helvetica", "", 7.8)
        with pdf.table(
            col_widths=(18, 68, 22, 30, 30, 22),
            borders_layout="ALL",
            line_height=4.5,
            padding=1.3,
        ) as tbl_e:
            hdr = tbl_e.row()
            for h in ["Cód.", "Descrição", "Qtd/Unid", "Valor Total", "Medido", "Exec."]:
                hdr.cell(_pdf_txt(h))
            for it in dados["eap"]:
                row = tbl_e.row()
                row.cell(_pdf_txt(it["codigo"]))
                row.cell(_pdf_txt(it["descricao"]))
                row.cell(_pdf_txt(it["qtd_unid"]))
                row.cell(_pdf_txt(_fmt_moeda(it["valor"])))
                row.cell(_pdf_txt(_fmt_moeda(it["medido"])))
                row.cell(_pdf_txt(f"{it['perc']:.1f}%"))

    # 5. BMs consolidados por contrato + grafico de barras
    _secao_titulo("5. BOLETINS DE MEDIÇÃO CONSOLIDADOS POR CONTRATO")
    grupos_bms = dados.get("bms_por_contrato") or []
    if not grupos_bms:
        pdf.set_font("Helvetica", "I", 8.5)
        pdf.cell(190, 5, "Nenhum boletim de medição lançado.", new_x="LMARGIN", new_y="NEXT")
    else:
        img_w_mm = 186.0
        img_h_mm = round(img_w_mm * _CHART_FIG_H / _CHART_FIG_W, 1)

        for g in grupos_bms:
            if pdf.get_y() > 245:
                pdf.add_page()

            tem_vc = float(g.get("valor_contrato") or 0.0) > 0
            pdf.set_font("Helvetica", "B", 8.5)
            pdf.set_text_color(27, 54, 93)
            pdf.cell(190, 5.5, _pdf_txt(g["contrato_label"]), new_x="LMARGIN", new_y="NEXT")

            pdf.set_font("Helvetica", "", 7.8)
            pdf.set_text_color(45, 45, 45)
            resumo_linha = (
                f"Contrato: {_fmt_moeda(g['valor_contrato']) if tem_vc else '-'} | "
                f"Total Medido: {_fmt_moeda(g['total_medido'])}"
                f"{(' (' + _fmt_perc(g['perc_total']) + ')') if tem_vc else ''} | "
                f"Saldo a Medir: {_fmt_moeda(g['saldo_contrato']) if tem_vc else '-'} | "
                f"Boletins: {g['qtd_bms']} BM(s) ({g['qtd_lancamentos']} item(ns))"
            )
            pdf.multi_cell(190, 4.3, _pdf_txt(resumo_linha), new_x="LMARGIN", new_y="NEXT")

            for al_bm in g.get("alertas_bm") or []:
                pdf.set_font("Helvetica", "I", 7.3)
                pdf.set_text_color(150, 80, 0)
                pdf.multi_cell(190, 3.9, _pdf_txt(f"* {al_bm}"), new_x="LMARGIN", new_y="NEXT")

            pdf.set_text_color(30, 30, 30)
            if not g["bms"]:
                pdf.set_font("Helvetica", "I", 8.0)
                pdf.cell(190, 4.8, "Nenhum boletim de medição lançado para este contrato.", new_x="LMARGIN", new_y="NEXT")
                pdf.ln(1.5)
                continue

            pdf.ln(0.8)
            pdf.set_font("Helvetica", "", 7.0)
            with pdf.table(
                col_widths=(18, 37, 11, 29, 17, 30, 18, 30),
                borders_layout="ALL",
                line_height=4.4,
                padding=1.2,
            ) as tbl_b:
                hdr = tbl_b.row()
                for h in ["Nº BM", "Período", "Itens", "Valor BM", "% Contr.", "Acumulado", "% Acum.", "Saldo"]:
                    hdr.cell(_pdf_txt(h))
                for b in g["bms"]:
                    row = tbl_b.row()
                    row.cell(_pdf_txt(b["numero_bm"]))
                    row.cell(_pdf_txt(b["periodo"]))
                    row.cell(str(b["qtd_itens"]))
                    row.cell(_pdf_txt(_fmt_moeda(b["valor_bm"])))
                    row.cell(_pdf_txt(_fmt_perc(b["perc_contrato"]) if tem_vc else "-"))
                    row.cell(_pdf_txt(_fmt_moeda(b["acumulado"])))
                    row.cell(_pdf_txt(_fmt_perc(b["perc_acumulado"]) if tem_vc else "-"))
                    row.cell(_pdf_txt(_fmt_moeda(b["saldo"]) if tem_vc else "-"))

            png_bytes = (
                graficos_png.get(g["contrato_id"])
                if graficos_png is not None
                else _gerar_png_grafico_bms(g)
            )
            if png_bytes:
                if pdf.get_y() + img_h_mm + 5 > 282:
                    pdf.add_page()
                y0 = pdf.get_y() + 2
                pdf.image(BytesIO(png_bytes), x=12, y=y0, w=img_w_mm, h=img_h_mm)
                pdf.set_y(y0 + img_h_mm + 3)
            else:
                pdf.ln(2.5)

    if incluir_detalhado and dados.get("bms_detalhados"):
        if pdf.get_y() > 245:
            pdf.add_page()
        pdf.set_font("Helvetica", "B", 8.5)
        pdf.set_text_color(27, 54, 93)
        pdf.cell(190, 5.5, _pdf_txt("Detalhamento dos Lançamentos de BM (por Item)"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(30, 30, 30)
        pdf.set_font("Helvetica", "", 6.8)
        with pdf.table(
            col_widths=(26, 18, 52, 34, 20, 24, 16),
            borders_layout="ALL",
            line_height=4.2,
            padding=1.1,
        ) as tbl_d:
            hdr = tbl_d.row()
            for h in ["Contrato", "Nº BM", "Item", "Período", "Qtd.", "Valor", "% Item"]:
                hdr.cell(_pdf_txt(h))
            for bd in dados["bms_detalhados"]:
                row = tbl_d.row()
                row.cell(_pdf_txt(bd["contrato"]))
                row.cell(_pdf_txt(bd["numero_bm"]))
                row.cell(_pdf_txt(bd["item"]))
                row.cell(_pdf_txt(bd["periodo"]))
                row.cell(_pdf_txt(bd["qtd_medida"]))
                row.cell(_pdf_txt(_fmt_moeda(bd["valor"])))
                row.cell(_pdf_txt(_fmt_perc(bd["perc"])))
        pdf.ln(1.5)

    # 6. Alertas e Encaminhamentos
    _secao_titulo("6. ALERTAS AUTOMÁTICOS E PONTOS DE ATENÇÃO")
    pdf.set_font("Helvetica", "", 8.5)
    for al in dados["alertas"]:
        pdf.multi_cell(190, 4.8, _pdf_txt(f"- {al}"), new_x="LMARGIN", new_y="NEXT")

    if dados["notas"]:
        pdf.ln(1.5)
        pdf.set_font("Helvetica", "B", 8.5)
        pdf.cell(190, 5, _pdf_txt("Notas / Encaminhamentos do Analista:"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 8.5)
        pdf.multi_cell(190, 4.8, _pdf_txt(dados["notas"]), new_x="LMARGIN", new_y="NEXT")

    return bytes(pdf.output())


def _set_cell_bg(cell, hex_color: str):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), hex_color)
    tc_pr.append(shd)


def _gerar_docx_briefing(
    dados: dict,
    graficos_png: dict[str, bytes | None] | None = None,
    incluir_detalhado: bool = False,
) -> bytes:
    doc = Document()
    sec = doc.sections[0]
    sec.page_width = Cm(21.0)
    sec.page_height = Cm(29.7)
    sec.top_margin = Cm(1.5)
    sec.bottom_margin = Cm(1.5)
    sec.left_margin = Cm(1.5)
    sec.right_margin = Cm(1.5)

    p_title = doc.add_paragraph()
    run_t = p_title.add_run("BRIEFING EXECUTIVO DO EMPREENDIMENTO")
    run_t.bold = True
    run_t.font.size = Pt(15)
    run_t.font.color.rgb = RGBColor(27, 54, 93)

    p_sub = doc.add_paragraph()
    run_s = p_sub.add_run(f"Emitido em {dados['emitido_em']} | Responsável: {dados['usuario']}")
    run_s.font.size = Pt(9)
    run_s.font.color.rgb = RGBColor(90, 90, 90)

    def _add_sec(titulo: str):
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(10)
        p.paragraph_format.space_after = Pt(4)
        r = p.add_run(titulo)
        r.bold = True
        r.font.size = Pt(11)
        r.font.color.rgb = RGBColor(27, 54, 93)

    # 1. Identificação
    _add_sec("1. Identificação do Empreendimento")
    tbl_id = doc.add_table(rows=4, cols=2)
    tbl_id.style = "Table Grid"
    tbl_id.alignment = WD_TABLE_ALIGNMENT.CENTER
    linhas_id = [
        ("Instrumento / Transferegov", dados["instrumento"]),
        ("Objeto da Obra", dados["descricao"]),
        ("Localização / Coordenadas", f"{dados['localizacao']} (Coord.: {dados['coordenadas']})"),
        ("Situação Atual", dados["situacao"]),
    ]
    for idx, (k, v) in enumerate(linhas_id):
        c0, c1 = tbl_id.rows[idx].cells[0], tbl_id.rows[idx].cells[1]
        c0.width = Cm(5.0)
        c1.width = Cm(13.0)
        _set_cell_bg(c0, "EBF0F8")
        c0.paragraphs[0].add_run(k).bold = True
        c1.paragraphs[0].add_run(str(v))

    # 2. KPIs
    _add_sec("2. Indicadores Físico-Financeiros Consolidados")
    tbl_kpi = doc.add_table(rows=2, cols=3)
    tbl_kpi.style = "Table Grid"
    kpis = [
        [
            ("Valor Global Contratado", _fmt_moeda(dados["total_contratado"])),
            ("Total Planejado (Metas)", _fmt_moeda(dados["total_metas"])),
            ("Total Medido Acumulado", f"{_fmt_moeda(dados['total_medido'])} ({dados['perc_exec']:.2f}%)"),
        ],
        [
            ("Saldo Financeiro a Executar", _fmt_moeda(dados["saldo_executar"])),
            ("Previsto até Hoje (Cronograma)", _fmt_moeda(dados["previsto_hoje"])),
            ("Aderência (Realizado / Previsto)", f"{dados['aderencia']:.1f}%"),
        ],
    ]
    for r_idx, row_vals in enumerate(kpis):
        for c_idx, (lbl, val) in enumerate(row_vals):
            cell = tbl_kpi.rows[r_idx].cells[c_idx]
            cell.width = Cm(6.0)
            p = cell.paragraphs[0]
            rl = p.add_run(f"{lbl}\n")
            rl.font.size = Pt(8.5)
            rl.font.color.rgb = RGBColor(80, 80, 80)
            rv = p.add_run(val)
            rv.bold = True
            rv.font.size = Pt(10.5)

    # 3. Contratos
    _add_sec("3. Contratos Vinculados")
    if not dados["contratos"]:
        doc.add_paragraph("Nenhum contrato vinculado.")
    else:
        tbl_c = doc.add_table(rows=1, cols=5)
        tbl_c.style = "Table Grid"
        headers_c = ["Tipo", "Nº Contrato", "Contratada", "Vigência", "Valor (R$)"]
        for i, h in enumerate(headers_c):
            cell = tbl_c.rows[0].cells[i]
            _set_cell_bg(cell, "1B365D")
            rh = cell.paragraphs[0].add_run(h)
            rh.bold = True
            rh.font.color.rgb = RGBColor(255, 255, 255)
        for c in dados["contratos"]:
            row = tbl_c.add_row().cells
            row[0].paragraphs[0].add_run(str(c["tipo"]))
            row[1].paragraphs[0].add_run(str(c["numero"]))
            row[2].paragraphs[0].add_run(str(c["contratada"]))
            row[3].paragraphs[0].add_run(str(c["vigencia"]))
            row[4].paragraphs[0].add_run(_fmt_moeda(c["valor"]))

    # 4. EAP
    _add_sec("4. Síntese da Estrutura Analítica (Metas e Submetas)")
    if not dados["eap"]:
        doc.add_paragraph("Nenhuma meta cadastrada.")
    else:
        tbl_e = doc.add_table(rows=1, cols=6)
        tbl_e.style = "Table Grid"
        headers_e = ["Código", "Descrição", "Qtd/Unid", "Valor Total", "Medido", "Exec. (%)"]
        for i, h in enumerate(headers_e):
            cell = tbl_e.rows[0].cells[i]
            _set_cell_bg(cell, "1B365D")
            rh = cell.paragraphs[0].add_run(h)
            rh.bold = True
            rh.font.color.rgb = RGBColor(255, 255, 255)
        for it in dados["eap"]:
            row = tbl_e.add_row().cells
            row[0].paragraphs[0].add_run(str(it["codigo"]))
            row[1].paragraphs[0].add_run(str(it["descricao"]))
            row[2].paragraphs[0].add_run(str(it["qtd_unid"]))
            row[3].paragraphs[0].add_run(_fmt_moeda(it["valor"]))
            row[4].paragraphs[0].add_run(_fmt_moeda(it["medido"]))
            row[5].paragraphs[0].add_run(f"{it['perc']:.2f}%")

    # 5. BMs consolidados por contrato + grafico
    _add_sec("5. Boletins de Medição Consolidados por Contrato")
    grupos_bms = dados.get("bms_por_contrato") or []
    if not grupos_bms:
        doc.add_paragraph("Nenhum boletim de medição lançado.")
    else:
        larguras_bm = [Cm(1.7), Cm(3.5), Cm(1.0), Cm(2.7), Cm(1.7), Cm(2.9), Cm(1.7), Cm(2.8)]
        headers_bm = ["Nº BM", "Período", "Itens", "Valor BM", "% Contr.", "Acumulado", "% Acum.", "Saldo"]
        for g in grupos_bms:
            tem_vc = float(g.get("valor_contrato") or 0.0) > 0
            p_c = doc.add_paragraph()
            p_c.paragraph_format.space_before = Pt(6)
            p_c.paragraph_format.space_after = Pt(2)
            rc = p_c.add_run(g["contrato_label"])
            rc.bold = True
            rc.font.size = Pt(9.5)
            rc.font.color.rgb = RGBColor(27, 54, 93)

            p_res = doc.add_paragraph()
            p_res.paragraph_format.space_after = Pt(3)
            r_res = p_res.add_run(
                f"Contrato: {_fmt_moeda(g['valor_contrato']) if tem_vc else '-'} | "
                f"Total Medido: {_fmt_moeda(g['total_medido'])}"
                f"{(' (' + _fmt_perc(g['perc_total']) + ')') if tem_vc else ''} | "
                f"Saldo a Medir: {_fmt_moeda(g['saldo_contrato']) if tem_vc else '-'} | "
                f"Boletins: {g['qtd_bms']} BM(s) ({g['qtd_lancamentos']} item(ns))"
            )
            r_res.font.size = Pt(8.2)

            for al_bm in g.get("alertas_bm") or []:
                p_al = doc.add_paragraph()
                p_al.paragraph_format.space_after = Pt(2)
                r_al = p_al.add_run(f"* {al_bm}")
                r_al.italic = True
                r_al.font.size = Pt(7.8)
                r_al.font.color.rgb = RGBColor(150, 80, 0)

            if not g["bms"]:
                doc.add_paragraph("Nenhum boletim de medição lançado para este contrato.")
                continue

            tbl_b = doc.add_table(rows=1, cols=8)
            tbl_b.style = "Table Grid"
            tbl_b.alignment = WD_TABLE_ALIGNMENT.CENTER
            tbl_b.autofit = False
            for i, h in enumerate(headers_bm):
                cell = tbl_b.rows[0].cells[i]
                cell.width = larguras_bm[i]
                _set_cell_bg(cell, "1B365D")
                rh = cell.paragraphs[0].add_run(h)
                rh.bold = True
                rh.font.size = Pt(7.8)
                rh.font.color.rgb = RGBColor(255, 255, 255)

            for b in g["bms"]:
                row = tbl_b.add_row().cells
                vals_row = [
                    str(b["numero_bm"]),
                    str(b["periodo"]),
                    str(b["qtd_itens"]),
                    _fmt_moeda(b["valor_bm"]),
                    _fmt_perc(b["perc_contrato"]) if tem_vc else "-",
                    _fmt_moeda(b["acumulado"]),
                    _fmt_perc(b["perc_acumulado"]) if tem_vc else "-",
                    _fmt_moeda(b["saldo"]) if tem_vc else "-",
                ]
                for i, v in enumerate(vals_row):
                    row[i].width = larguras_bm[i]
                    rv = row[i].paragraphs[0].add_run(v)
                    rv.font.size = Pt(7.6)

            png_bytes = (
                graficos_png.get(g["contrato_id"])
                if graficos_png is not None
                else _gerar_png_grafico_bms(g)
            )
            if png_bytes:
                p_img = doc.add_paragraph()
                p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p_img.paragraph_format.space_before = Pt(4)
                p_img.paragraph_format.space_after = Pt(6)
                p_img.add_run().add_picture(BytesIO(png_bytes), width=Cm(17.5))

    if incluir_detalhado and dados.get("bms_detalhados"):
        p_dt = doc.add_paragraph()
        p_dt.paragraph_format.space_before = Pt(6)
        p_dt.paragraph_format.space_after = Pt(3)
        rdt = p_dt.add_run("Detalhamento dos Lançamentos de BM (por Item)")
        rdt.bold = True
        rdt.font.size = Pt(9.5)
        rdt.font.color.rgb = RGBColor(27, 54, 93)

        larg_d = [Cm(2.6), Cm(1.7), Cm(4.8), Cm(3.2), Cm(1.9), Cm(2.3), Cm(1.5)]
        tbl_d = doc.add_table(rows=1, cols=7)
        tbl_d.style = "Table Grid"
        tbl_d.alignment = WD_TABLE_ALIGNMENT.CENTER
        tbl_d.autofit = False
        for i, h in enumerate(["Contrato", "Nº BM", "Item", "Período", "Qtd.", "Valor (R$)", "% Item"]):
            cell = tbl_d.rows[0].cells[i]
            cell.width = larg_d[i]
            _set_cell_bg(cell, "1B365D")
            rh = cell.paragraphs[0].add_run(h)
            rh.bold = True
            rh.font.size = Pt(7.5)
            rh.font.color.rgb = RGBColor(255, 255, 255)
        for bd in dados["bms_detalhados"]:
            row = tbl_d.add_row().cells
            vals_d = [
                str(bd["contrato"]),
                str(bd["numero_bm"]),
                str(bd["item"]),
                str(bd["periodo"]),
                str(bd["qtd_medida"]),
                _fmt_moeda(bd["valor"]),
                _fmt_perc(bd["perc"]),
            ]
            for i, v in enumerate(vals_d):
                row[i].width = larg_d[i]
                rv = row[i].paragraphs[0].add_run(v)
                rv.font.size = Pt(7.3)

    # 6. Alertas e Encaminhamentos
    _add_sec("6. Alertas Automáticos e Pontos de Atenção")
    for al in dados["alertas"]:
        doc.add_paragraph(str(al), style="List Bullet")

    if dados["notas"]:
        p_n = doc.add_paragraph()
        p_n.add_run("Notas / Encaminhamentos do Analista:").bold = True
        doc.add_paragraph(dados["notas"])

    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def renderizar_modulo_briefing(
    supabase: Client,
    empreendimentos: list[dict],
    contratos: list[dict],
    perfil_usuario: str = "consulta",
    empreendimentos_permitidos: list[str] | None = None,
    usuario_email: str = "",
):
    st.title("📄 Briefing Executivo do Empreendimento")

    if not empreendimentos:
        st.info("Cadastre primeiro um empreendimento na aba **Empreendimentos & Contratos**.")
        return

    opcoes_emp = {
        f"{e.get('numero_transferegov') or 'Sem Transferegov'} - {e['descricao']}": e
        for e in empreendimentos
    }
    emp_sel = opcoes_emp[st.selectbox("Selecione o Empreendimento:", list(opcoes_emp.keys()), key="sel_emp_briefing")]

    with st.expander("📝 Opções e Notas Executivas do Briefing"):
        notas_analista = st.text_area(
            "Observações, gargalos ou próximos passos para constar na ficha e nos arquivos exportados:",
            height=90,
            key=f"notas_briefing_{emp_sel['id']}",
        )
        incluir_bms_detalhados = st.checkbox(
            "Incluir também o detalhamento linha a linha dos BMs (por item) nos arquivos PDF/DOCX",
            value=False,
            key=f"chk_det_bm_br_{emp_sel['id']}",
        )

    dados = _coletar_dados_briefing(supabase, emp_sel, contratos, usuario_email, notas_analista)
    graficos_png = {
        g["contrato_id"]: _gerar_png_grafico_bms(g)
        for g in dados["bms_por_contrato"]
        if g["bms"]
    }

    slug = (emp_sel.get("numero_transferegov") or emp_sel["descricao"][:25]).replace("/", "_").replace(" ", "_")
    col_pdf, col_docx, _ = st.columns([1.4, 1.5, 3])
    col_pdf.download_button(
        label="📕 Exportar Briefing (PDF)",
        data=_gerar_pdf_briefing(dados, graficos_png=graficos_png, incluir_detalhado=incluir_bms_detalhados),
        file_name=f"Briefing_{slug}.pdf",
        mime="application/pdf",
        type="primary",
        use_container_width=True,
    )
    col_docx.download_button(
        label="📘 Exportar Briefing (Word .docx)",
        data=_gerar_docx_briefing(dados, graficos_png=graficos_png, incluir_detalhado=incluir_bms_detalhados),
        file_name=f"Briefing_{slug}.docx",
        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        use_container_width=True,
    )

    st.divider()

    # 1. Identificação
    st.subheader("1. Identificação do Empreendimento")
    c_id1, c_id2, c_id3 = st.columns([1.2, 1.2, 1])
    c_id1.markdown(f"**Instrumento / Transferegov:**  \n{dados['instrumento']}")
    c_id2.markdown(f"**Localização:**  \n{dados['localizacao']} (`{dados['coordenadas']}`)")
    c_id3.markdown(f"**Situação Atual:**  \n{dados['situacao']}")
    st.markdown(f"**Objeto:** {dados['descricao']}")

    st.divider()

    # 2. KPIs
    st.subheader("2. Indicadores Físico-Financeiros Consolidados")
    k1, k2, k3 = st.columns(3)
    k1.metric("Valor Global Contratado", _fmt_moeda(dados["total_contratado"]))
    k2.metric("Total Planejado (Metas)", _fmt_moeda(dados["total_metas"]))
    k3.metric("Total Medido Acumulado", _fmt_moeda(dados["total_medido"]), f"{dados['perc_exec']:.2f}% do contratado")

    k4, k5, k6 = st.columns(3)
    k4.metric("Saldo Financeiro a Executar", _fmt_moeda(dados["saldo_executar"]))
    k5.metric("Previsto até Hoje (Cronograma)", _fmt_moeda(dados["previsto_hoje"]))
    k6.metric("Aderência (Realizado / Previsto)", f"{dados['aderencia']:.1f}%")

    st.divider()

    # 3. Contratos
    st.subheader("3. Contratos Vinculados")
    if not dados["contratos"]:
        st.info("Nenhum contrato vinculado a este empreendimento.")
    else:
        st.dataframe(
            pd.DataFrame(dados["contratos"]).rename(columns={
                "tipo": "Tipo",
                "numero": "Nº Contrato",
                "contratada": "Contratada",
                "vigencia": "Vigência",
                "valor": "Valor Contratado (R$)",
                "alocado": "Alocado em Metas (R$)",
            }),
            use_container_width=True,
            hide_index=True,
            column_config={
                "Valor Contratado (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                "Alocado em Metas (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
            },
        )

    # 4. EAP
    st.subheader("4. Síntese da Estrutura Analítica (Metas e Submetas)")
    if not dados["eap"]:
        st.info("Nenhuma meta cadastrada.")
    else:
        st.dataframe(
            pd.DataFrame(dados["eap"]).rename(columns={
                "nivel": "Nível",
                "codigo": "Código",
                "descricao": "Descrição",
                "qtd_unid": "Qtd. / Unid.",
                "valor": "Valor Total (R$)",
                "medido": "Medido (R$)",
                "saldo": "Saldo (R$)",
                "perc": "Execução (%)",
                "periodo": "Período",
            }),
            use_container_width=True,
            hide_index=True,
            column_config={
                "Valor Total (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                "Medido (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                "Saldo (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                "Execução (%)": st.column_config.NumberColumn(format="%.2f%%"),
            },
        )

    st.divider()

    # 5. BMs consolidados por contrato + grafico + detalhamento em expander
    st.subheader("5. Boletins de Medição por Contrato")
    grupos_bms = dados["bms_por_contrato"]
    if not dados["bms_detalhados"]:
        st.info("Nenhum BM lançado.")
    else:
        grupos_exibir = grupos_bms
        if len(grupos_bms) > 1:
            mapa_filtro_g = {"Todos os contratos": None}
            for _g in grupos_bms:
                mapa_filtro_g[_g["contrato_label"]] = _g["contrato_id"]
            escolha_g = st.selectbox(
                "Filtrar resumo de BMs por contrato:",
                list(mapa_filtro_g.keys()),
                key=f"filtro_br_bm_cont_{emp_sel['id']}",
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
                    key=f"chart_bm_br_{emp_sel['id']}_{g['contrato_id']}",
                )

        with st.expander(
            f"📋 Ver detalhamento linha a linha dos lançamentos ({len(dados['bms_detalhados'])} registro(s))",
            expanded=False,
        ):
            st.dataframe(
                pd.DataFrame([
                    {
                        "Contrato": b["contrato"],
                        "Nº BM": b["numero_bm"],
                        "Meta": b["meta"],
                        "Submeta": b["submeta"],
                        "Período": b["periodo"],
                        "Qtd. Medida": b["qtd_medida"],
                        "Valor (R$)": b["valor"],
                        "% Item": b["perc"],
                    }
                    for b in dados["bms_detalhados"]
                ]),
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Valor (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                    "% Item": st.column_config.NumberColumn(format="%.2f%%"),
                },
            )

        if any(g["bms"] and graficos_png.get(g["contrato_id"]) is None for g in grupos_bms):
            st.caption("Instale 'matplotlib' para incluir o gráfico de barras nos ficheiros PDF e DOCX exportados.")

    st.divider()

    # 6. Alertas e Encaminhamentos
    st.subheader("6. Alertas e Pontos de Atenção")
    for al in dados["alertas"]:
        st.warning(al)
    if dados["notas"]:
        st.info(f"**Notas do Analista:**\n\n{dados['notas']}")
