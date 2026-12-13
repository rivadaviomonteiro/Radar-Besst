if dados["dy_12m"] is None and info.get("dividendYield") is not None:
            dados["dy_12m"] = _normalizar_dy_pct(info.get("dividendYield"))

            margem_pct = ((preco_teto - preco) / preco_teto) * 100.0
            dados["_preco_teto_bazin_preciso"] = preco_teto
            dados["_margem_seguranca_pct_precisa"] = margem_pct
            dados["preco_teto_bazin"] = round(preco_teto, 2)
            dados["margem_seguranca_pct"] = round(margem_pct, 1)
            dados["margem_seguranca_pct"] = margem_pct
            if dados["dy_12m"] is None:
def buscar_manchetes(ticker: str, max_itens: int = 5) -> list:
    query = urllib.parse.quote(f"{ticker} OR {ticker[:4]} dividendos inadimplência gestão resultado")
    nome = NOMES_EMPRESAS.get(ticker, ticker)
    consulta = f'"{ticker}" OR "{nome}" (dividendos OR inadimplência OR gestão OR resultado)'
    query = urllib.parse.quote(consulta)
    url = f"https://news.google.com/rss/search?q={query}&hl=pt-BR&gl=BR&ceid=BR:pt-419"
            "risco_estrutural": False,
            "resumo_risco": "Nenhuma manchete relevante encontrada no feed recente.",
            "resumo_risco": "Nenhuma manchete relevante encontrada no feed; risco não avaliado.",
        }
        "risco_estrutural": False,
        "avaliacao_disponivel": False,
        "resumo_risco": f"{len(manchetes)} manchete(s) encontrada(s); sem alerta crítico confirmado pela IA.",
        "resumo_risco": f"{len(manchetes)} manchete(s) encontrada(s); risco ainda não avaliado.",
    }
            if texto:
                resultado["risco_estrutural"] = texto.upper().startswith("RISCO_ALTO")
                texto_upper = texto.upper().strip()
                if texto_upper.startswith("RISCO_ALTO:"):
                    resultado["risco_estrutural"] = True
                    resultado["avaliacao_disponivel"] = True
                elif texto_upper.startswith("RISCO_BAIXO:"):
                    resultado["avaliacao_disponivel"] = True
                else:
                    resultado["resumo_risco"] = "Resposta da IA fora do formato esperado; risco não avaliado."
                    return resultado
                resultado["resumo_risco"] = texto
        else:
            resultado["resumo_risco"] = f"IA indisponível (HTTP {resp.status_code}); risco não avaliado."
    except requests.RequestException:
        pass
        resultado["resumo_risco"] = "Falha ao consultar a IA; risco não avaliado."

    preco = dados.get("preco")
    teto = dados.get("preco_teto_bazin")
    teto = dados.get("_preco_teto_bazin_preciso", dados.get("preco_teto_bazin"))


    if not ia_risco.get("avaliacao_disponivel", False):
        return {
            "sinal": "DADOS INCOMPLETOS — RISCO NÃO AVALIADO",
            "prioridade": 5,
            "motivo": "Preço e teto foram calculados, mas o risco das notícias não foi validado pela IA.",
        }

    acima_teto_pct = ((preco - teto) / teto) * 100.0 if preco > teto else 0.0
    alertas_acionaveis = []
    relatorio_completo = ["RADAR BESST + JACARÉ — RELATÓRIO AUTOMÁTICO\n"]
    tem_pendencias = False
    gerado_em = datetime.now().astimezone().strftime("%d/%m/%Y %H:%M %Z")
    relatorio_completo = [
        f"RADAR BESST + JACARÉ — RELATÓRIO AUTOMÁTICO\nGerado em: {gerado_em} (não é o horário de atualização das fontes)\n"
        "Critérios: teto Bazin = proventos pagos nos últimos 12 meses / DY-meta; "
        "margem positiva indica preço abaixo do teto. Dados dependem das fontes consultadas.\n"
    ]

        decisao = classificar_acao(dados, ia_risco)
        if decisao["sinal"].startswith("DADOS INCOMPLETOS"):
            tem_pendencias = True

        teto_str = f"R$ {dados['preco_teto_bazin']:.2f}" if dados["preco_teto_bazin"] is not None else "N/D"
        margem_str = f"{dados['margem_seguranca_pct']}%" if dados["margem_seguranca_pct"] is not None else "N/D"
        margem_str = f"{dados['margem_seguranca_pct']:.1f}%" if dados["margem_seguranca_pct"] is not None else "N/D"
        dy_str = f"{dados['dy_12m']:.2f}%" if dados["dy_12m"] is not None else "N/D"
            "DADOS INCOMPLETOS",
            "DADOS INCOMPLETOS — RISCO NÃO AVALIADO",
            "REVISAR DADO DE DIVIDENDO",
        enviar_whatsapp(msg_whats)
        enviar_email("Radar BESST + Jacaré: Alertas de Aporte / Risco", texto_email)
        enviar_email(f"Radar BESST + Jacaré — Alertas ({gerado_em})", texto_email)
    else:
        assunto = "Relatório com dados pendentes" if tem_pendencias else "Sem alertas acionáveis"
        enviar_email(f"Radar BESST + Jacaré — {assunto} ({gerado_em})", texto_email)

if __name__ == "__main__":
    rodar_monitor()
    rodar_monitor()
