import os
import time
import smtplib
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import requests
import yfinance as yf

# ==============================================================================
# 1. CONFIGURAÇÃO DA LISTA DE AÇÕES (Basta adicionar ou remover tickers aqui)
# ==============================================================================
TICKERS = [
    "BBAS3", "ITSA4", "ISAE4", "CXSE3", "BBSE3",
    "VIVT3", "KLBN4", "AURE3", "TAEE11", "CYRE3",
    "ALOS3", "B3SA3", "PETR4"
]

# Parâmetros do método BESST + Jacaré
META_DIVIDEND_YIELD = 0.06      # 6% ao ano (Preço-Teto Bazin = DPA / 0.06)
DESCONTO_JACARE_MIN = 0.15      # 15% abaixo do Preço-Teto = Compra Forte ("Boca do Jacaré")
ESTIRAMENTO_VENDA_MAX = 0.40    # 40% acima do Preço-Teto = Alerta de revisão/realização
DY_MAXIMO_REALISTA_PCT = 25.0   # Trava contra dados corrompidos/duplicados de DY em APIs

# Variáveis de ambiente (configure no GitHub Secrets ou no seu .env)
BRAPI_TOKEN = os.getenv("BRAPI_TOKEN", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")

WHATSAPP_PHONE = os.getenv("WHATSAPP_PHONE", "")      # Ex: 5585999999999
WHATSAPP_APIKEY = os.getenv("WHATSAPP_APIKEY", "")    # Chave do CallMeBot

EMAIL_SENDER = os.getenv("EMAIL_SENDER", "")
EMAIL_PASSWORD = os.getenv("EMAIL_PASSWORD", "")    # App Password do Gmail
EMAIL_RECEIVER = os.getenv("EMAIL_RECEIVER", "")


# ==============================================================================
# 2. FUNÇÃO RESPONSIVA DE REQUISIÇÃO (Retry + Timeout)
# ==============================================================================
def requisicao_segura(url: str, params: dict = None, headers: dict = None, tentativas: int = 3):
    for i in range(tentativas):
        try:
            resp = requests.get(url, params=params, headers=headers, timeout=12)
            if resp.status_code == 200:
                return resp
            if resp.status_code in (429, 500, 502, 503, 504):
                time.sleep(2 ** i)
        except requests.RequestException:
            time.sleep(2 ** i)
    return None


def _parse_data_iso(valor) -> datetime | None:
    if not valor:
        return None
    texto = str(valor).strip()[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(texto, fmt)
        except ValueError:
            continue
    return None


def _normalizar_dy_pct(dy_raw: float | None) -> float | None:
    if dy_raw is None:
        return None
    val = float(dy_raw)
    if val <= 0:
        return None
    dy_pct = val * 100.0 if val <= 1.0 else val
    if dy_pct > DY_MAXIMO_REALISTA_PCT:
        return None
    return round(dy_pct, 2)


# ==============================================================================
# 3. COLETA AUTOMÁTICA DE COTAÇÃO, INDICADORES E HISTÓRICO (B3)
# ==============================================================================
def obter_dados_acao(ticker: str) -> dict:
    """Busca cotação, dividendos dos últimos 12 meses e indicadores da B3."""
    dados = {
        "ticker": ticker,
        "preco": None,
        "dpa_12m": None,
        "dy_12m": None,
        "pl": None,
        "p_vp": None,
        "roe": None,
        "divida_ebitda": None,
        "acima_mm21": None,
        "variacao_3m_pct": None,
        "dado_dividendo_suspeito": False,
    }

    limite_12m = datetime.now() - timedelta(days=365)

    # 1) Tenta brapi.dev com dividendos e série histórica
    params = {"dividends": "true", "range": "3mo", "interval": "1d"}
    if BRAPI_TOKEN:
        params["token"] = BRAPI_TOKEN

    resp = requisicao_segura(f"https://brapi.dev/api/quote/{ticker}", params=params)
    if resp:
        payload = resp.json().get("results", [])
        if payload:
            item = payload[0]
            preco_brapi = item.get("regularMarketPrice")
            if preco_brapi and float(preco_brapi) > 0:
                dados["preco"] = float(preco_brapi)

            dados["pl"] = item.get("priceEarnings")
            dados["p_vp"] = item.get("priceToBook")

            divs = item.get("dividendsData", {}).get("cashDividends", [])
            if divs:
                total_div = 0.0
                for d in divs:
                    dt_pag = _parse_data_iso(d.get("paymentDate") or d.get("lastDatePrior"))
                    valor_div = float(d.get("rate") or 0.0)
                    if valor_div > 0 and (dt_pag is None or dt_pag >= limite_12m):
                        total_div += valor_div
                if total_div > 0:
                    dados["dpa_12m"] = round(total_div, 4)

            hist = item.get("historicalDataPrice", [])
            closes = [float(h["close"]) for h in hist if h.get("close") is not None]
            if len(closes) >= 2 and closes[0] > 0:
                dados["variacao_3m_pct"] = round(((closes[-1] - closes[0]) / closes[0]) * 100, 2)
            if len(closes) >= 21:
                mm21 = sum(closes[-21:]) / 21
                dados["acima_mm21"] = closes[-1] >= mm21

    # 2) Complementa com yfinance para dados faltantes
    try:
        tk_yf = yf.Ticker(f"{ticker}.SA")
        info = tk_yf.info or {}
        hist_yf = tk_yf.history(period="3mo")

        if dados["preco"] is None:
            preco_yf = info.get("currentPrice") or info.get("regularMarketPrice")
            if preco_yf and float(preco_yf) > 0:
                dados["preco"] = float(preco_yf)

        if dados["pl"] is None:
            dados["pl"] = info.get("trailingPE")

        if dados["p_vp"] is None:
            dados["p_vp"] = info.get("priceToBook")

        if dados["roe"] is None and info.get("returnOnEquity") is not None:
            dados["roe"] = round(float(info["returnOnEquity"]) * 100, 2)

        if dados["divida_ebitda"] is None and info.get("debtToEbitda") is not None:
            dados["divida_ebitda"] = round(float(info["debtToEbitda"]), 2)

        if dados["dpa_12m"] is None and info.get("dividendRate") is not None:
            dpa_yf = float(info["dividendRate"])
            if dpa_yf > 0:
                dados["dpa_12m"] = round(dpa_yf, 4)

        if dados["dy_12m"] is None and info.get("dividendYield") is not None:
            dados["dy_12m"] = _normalizar_dy_pct(info.get("dividendYield"))

        if not hist_yf.empty and len(hist_yf["Close"]) >= 2:
            closes_yf = [float(x) for x in hist_yf["Close"].dropna().tolist() if float(x) > 0]
            if dados["variacao_3m_pct"] is None and len(closes_yf) >= 2:
                dados["variacao_3m_pct"] = round(((closes_yf[-1] - closes_yf[0]) / closes_yf[0]) * 100, 2)
            if dados["acima_mm21"] is None and len(closes_yf) >= 21:
                mm21_yf = sum(closes_yf[-21:]) / 21
                dados["acima_mm21"] = closes_yf[-1] >= mm21_yf
            if dados["preco"] is None and closes_yf:
                dados["preco"] = closes_yf[-1]
    except Exception:
        pass

    preco = dados["preco"]
    dpa = dados["dpa_12m"]

    if preco and preco > 0 and dpa and dpa > 0:
        dy_calculado_pct = (dpa / preco) * 100.0
        if dy_calculado_pct > DY_MAXIMO_REALISTA_PCT:
            dados["dado_dividendo_suspeito"] = True
            dados["dpa_12m"] = None
            dados["dy_12m"] = None
            dados["preco_teto_bazin"] = None
            dados["margem_seguranca_pct"] = None
        else:
            preco_teto = dpa / META_DIVIDEND_YIELD
            # Margem positiva = abaixo do teto; margem negativa = acima do teto
            margem_pct = ((preco_teto - preco) / preco_teto) * 100.0
            dados["preco_teto_bazin"] = round(preco_teto, 2)
            dados["margem_seguranca_pct"] = round(margem_pct, 1)
            if dados["dy_12m"] is None:
                dados["dy_12m"] = round(dy_calculado_pct, 2)
    else:
        dados["preco_teto_bazin"] = None
        dados["margem_seguranca_pct"] = None

    return dados


# ==============================================================================
# 4. BUSCA DE NOTÍCIAS E FILTRO ANTI-LATERALIZAÇÃO COM IA (GEMINI)
# ==============================================================================
def buscar_manchetes(ticker: str, max_itens: int = 5) -> list:
    query = urllib.parse.quote(f"{ticker} OR {ticker[:4]} dividendos inadimplência gestão resultado")
    url = f"https://news.google.com/rss/search?q={query}&hl=pt-BR&gl=BR&ceid=BR:pt-419"
    resp = requisicao_segura(url)
    manchetes = []
    if resp:
        try:
            root = ET.fromstring(resp.content)
            for item in root.findall(".//item")[:max_itens]:
                titulo = item.find("title")
                pub_date = item.find("pubDate")
                if titulo is not None and titulo.text:
                    data_str = pub_date.text[:16] if pub_date is not None and pub_date.text else ""
                    manchetes.append(f"- {titulo.text} ({data_str})")
        except ET.ParseError:
            pass
    return manchetes


def analisar_risco_lateralizacao_ia(dados: dict, manchetes: list) -> dict:
    """Avalia se há risco estrutural de lateralização (inadimplência, gestão, queda de lucro)."""
    resultado = {
        "risco_estrutural": False,
        "resumo_risco": "Sem alertas críticos detectados nas manchetes recentes.",
    }
    if not GEMINI_API_KEY or not manchetes:
        return resultado

    prompt = (
        f"Você é um analista de ações de dividendos na B3 (método BESST e preço-teto de Bazin).\n"
        f"Analise o ativo {dados['ticker']} (Preço: R$ {dados['preco']}, Margem vs Teto: {dados['margem_seguranca_pct']}%, "
        f"ROE: {dados['roe']}%, Dívida/EBITDA: {dados['divida_ebitda']}, Acima MM21: {dados['acima_mm21']}).\n"
        f"Manchetes recentes:\n" + "\n".join(manchetes) + "\n\n"
        f"Responda em NO MÁXIMO 2 frases curtas em português:\n"
        f"1) Comece com 'RISCO_ALTO:' se houver indício de inadimplência crescente, mudança de gestão/CEO relevante, "
        f"queda de lucro ou fator que possa manter a ação lateralizada por muitos meses; ou comece com 'RISCO_BAIXO:' "
        f"se parecer ruído de curto prazo/mercado.\n"
        f"2) Explique objetivamente o motivo."
    )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={GEMINI_API_KEY}"
    body = {"contents": [{"parts": [{"text": prompt}]}]}

    try:
        resp = requests.post(url, json=body, timeout=15)
        if resp.status_code == 200:
            texto = (
                resp.json()
                .get("candidates", [{}])[0]
                .get("content", {})
                .get("parts", [{}])[0]
                .get("text", "")
                .strip()
            )
            if texto:
                resultado["risco_estrutural"] = texto.upper().startswith("RISCO_ALTO")
                resultado["resumo_risco"] = texto
    except requests.RequestException:
        pass

    return resultado


# ==============================================================================
# 5. MOTOR DE DECISÃO BESST + JACARÉ
# ==============================================================================
def classificar_acao(dados: dict, ia_risco: dict) -> dict:
    margem = dados.get("margem_seguranca_pct")
    roe = dados.get("roe")
    divida = dados.get("divida_ebitda")
    acima_mm21 = dados.get("acima_mm21")
    preco = dados.get("preco")
    teto = dados.get("preco_teto_bazin")

    if dados.get("dado_dividendo_suspeito"):
        return {
            "sinal": "REVISAR DADO DE DIVIDENDO",
            "prioridade": 4,
            "motivo": "Dividend Yield retornado acima do limite realista; conferir fonte de proventos.",
        }

    if margem is None or preco is None or teto is None or teto <= 0:
        return {
            "sinal": "DADOS INCOMPLETOS",
            "prioridade": 5,
            "motivo": "Sem histórico suficiente de proventos ou cotação para calcular teto.",
        }

    # Percentual efetivo de quanto o preço está acima do teto (quando preco > teto)
    acima_teto_pct = ((preco - teto) / teto) * 100.0 if preco > teto else 0.0

    # Deterioração severa combinada de fundamentos
    fundamentos_criticos = (
        roe is not None and roe < 5.0 and divida is not None and divida > 4.5
    )
    if fundamentos_criticos and (ia_risco["risco_estrutural"] or acima_teto_pct >= (ESTIRAMENTO_VENDA_MAX * 100)):
        return {
            "sinal": "REVISAR / RISCO DE VENDA",
            "prioridade": 1,
            "motivo": "Fundamentos pressionados combinados com estiramento ou risco estrutural.",
        }

    # Esticada acima do Preço-Teto (exige estiramento relevante + risco estrutural ou fundamentos fracos)
    if acima_teto_pct >= (ESTIRAMENTO_VENDA_MAX * 100):
        if ia_risco["risco_estrutural"] or fundamentos_criticos:
            return {
                "sinal": "ESTIÇADA / AVALIAR VENDA",
                "prioridade": 2,
                "motivo": f"Preço {acima_teto_pct:.1f}% acima do Preço-Teto Bazin com alerta de risco.",
            }
        return {
            "sinal": "ACIMA DO TETO / ATENÇÃO",
            "prioridade": 3,
            "motivo": f"Preço {acima_teto_pct:.1f}% acima do Preço-Teto Bazin sem alerta crítico; evitar compras apressadas.",
        }

    # Abaixo do Preço-Teto -> checa filtro anti-lateralização
    if margem >= (DESCONTO_JACARE_MIN * 100):
        if ia_risco["risco_estrutural"]:
            return {
                "sinal": "OPORTUNIDADE COM CAUTELA (ANTI-LATERALIZAÇÃO)",
                "prioridade": 2,
                "motivo": f"Margem de {margem:.1f}% abaixo do teto, mas há alerta estrutural nas notícias.",
            }
        if acima_mm21 is False:
            return {
                "sinal": "BOCA DO JACARÉ / OBSERVAR TENDÊNCIA",
                "prioridade": 2,
                "motivo": f"Margem de {margem:.1f}% abaixo do teto, mas cotação ainda abaixo da MM21.",
            }
        return {
            "sinal": "BOCA DO JACARÉ (COMPRA FORTE)",
            "prioridade": 1,
            "motivo": f"Margem de {margem:.1f}% abaixo do teto e acima da MM21 sem alerta estrutural.",
        }

    if margem > 0:
        if ia_risco["risco_estrutural"]:
            return {
                "sinal": "ABAIXO DO TETO / AGUARDAR DEFINIÇÃO",
                "prioridade": 3,
                "motivo": f"Margem de {margem:.1f}% abaixo do teto, mas notícia aponta cautela.",
            }
        return {
            "sinal": "APORTE RECOMENDADO",
            "prioridade": 2,
            "motivo": f"Margem positiva de {margem:.1f}% abaixo do Preço-Teto.",
        }

    return {
        "sinal": "MANTER / NÃO APORTAR",
        "prioridade": 4,
        "motivo": f"Preço {acima_teto_pct:.1f}% acima do Preço-Teto. Segurar posição.",
    }


# ==============================================================================
# 6. ENVIO RESPONSIVO DE ALERTAS (WHATSAPP CURTO + E-MAIL COMPLETO)
# ==============================================================================
def enviar_whatsapp(mensagem: str):
    if not (WHATSAPP_PHONE and WHATSAPP_APIKEY):
        return
    texto_limpo = mensagem[:1400]
    url = (
        f"https://api.callmebot.com/whatsapp.php"
        f"?phone={urllib.parse.quote(WHATSAPP_PHONE)}"
        f"&text={urllib.parse.quote(texto_limpo)}"
        f"&apikey={urllib.parse.quote(WHATSAPP_APIKEY)}"
    )
    requisicao_segura(url)


def enviar_email(assunto: str, corpo_texto: str):
    if not (EMAIL_SENDER and EMAIL_PASSWORD and EMAIL_RECEIVER):
        return
    msg = MIMEMultipart()
    msg["From"] = EMAIL_SENDER
    msg["To"] = EMAIL_RECEIVER
    msg["Subject"] = assunto
    msg.attach(MIMEText(corpo_texto, "plain", "utf-8"))

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15) as server:
            server.login(EMAIL_SENDER, EMAIL_PASSWORD)
            server.send_message(msg)
    except Exception:
        pass


# ==============================================================================
# 7. EXECUÇÃO PRINCIPAL
# ==============================================================================
def rodar_monitor():
    alertas_acionaveis = []
    relatorio_completo = ["RADAR BESST + JACARÉ — RELATÓRIO AUTOMÁTICO\n"]

    for ticker in TICKERS:
        dados = obter_dados_acao(ticker)
        manchetes = buscar_manchetes(ticker)
        ia_risco = analisar_risco_lateralizacao_ia(dados, manchetes)
        decisao = classificar_acao(dados, ia_risco)

        preco_str = f"R$ {dados['preco']:.2f}" if dados["preco"] is not None else "N/D"
        teto_str = f"R$ {dados['preco_teto_bazin']:.2f}" if dados["preco_teto_bazin"] is not None else "N/D"
        margem_str = f"{dados['margem_seguranca_pct']}%" if dados["margem_seguranca_pct"] is not None else "N/D"
        dy_str = f"{dados['dy_12m']:.2f}%" if dados["dy_12m"] is not None else "N/D"

        bloco = (
            f"*{ticker}* — {decisao['sinal']}\n"
            f"Preço: {preco_str} | Teto Bazin: {teto_str} | Margem: {margem_str} | DY: {dy_str}\n"
            f"Análise: {decisao['motivo']}\n"
            f"Contexto: {ia_risco['resumo_risco']}"
        )
        relatorio_completo.append(bloco + "\n" + "-" * 35)

        sinais_sem_alerta = {
            "MANTER / NÃO APORTAR",
            "DADOS INCOMPLETOS",
            "REVISAR DADO DE DIVIDENDO",
            "ACIMA DO TETO / ATENÇÃO",
        }
        if decisao["sinal"] not in sinais_sem_alerta:
            alertas_acionaveis.append(
                f"*{ticker}* [{decisao['sinal']}]\n"
                f"Preço: {preco_str} | Teto: {teto_str} ({margem_str})\n"
                f"{ia_risco['resumo_risco']}"
            )

    texto_email = "\n".join(relatorio_completo)
    print(texto_email)

    if alertas_acionaveis:
        msg_whats = "RADAR B3 (BESST + JACARÉ)\n\n" + "\n\n".join(alertas_acionaveis)
        enviar_whatsapp(msg_whats)
        enviar_email("Radar BESST + Jacaré: Alertas de Aporte / Risco", texto_email)


if __name__ == "__main__":
    rodar_monitor()
