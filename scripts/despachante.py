#!/usr/bin/env python3
"""Despachante (sem IA, grátis): confere o painel e só aciona as tarefas do Claude quando há trabalho.
Roda no GitHub Actions a cada 15 min. Segredos: SUPABASE_URL, SUPABASE_SECRET_KEY,
FIRE_URL_PRODUCAO/FIRE_TOKEN_PRODUCAO, FIRE_URL_PUBLICACAO/FIRE_TOKEN_PUBLICACAO, FIRE_URL_ROTEIROS/FIRE_TOKEN_ROTEIROS."""
import json, os, sys, urllib.request
from datetime import datetime, timezone, timedelta

if not os.environ.get('SUPABASE_URL') or not os.environ.get('SUPABASE_SECRET_KEY'):
    print('Segredos do Supabase ainda não configurados; nada a fazer.'); sys.exit(0)
U, K = os.environ['SUPABASE_URL'].rstrip('/'), os.environ['SUPABASE_SECRET_KEY']
AGORA = datetime.now(timezone.utc)

def sb(method, path, body=None):
    r = urllib.request.Request(f'{U}/rest/v1{path}', method=method, data=json.dumps(body).encode() if body is not None else None,
        headers={'apikey': K, 'Authorization': f'Bearer {K}', 'Content-Type': 'application/json', 'Prefer': 'return=minimal'})
    with urllib.request.urlopen(r, timeout=30) as f:
        t = f.read(); return json.loads(t) if t else None

def quando(s):
    try: return datetime.fromisoformat(str(s).replace('Z', '+00:00'))
    except Exception: return None

def recente(d, campo, minutos):
    t = quando(d.get(campo)); return t is not None and AGORA - t < timedelta(minutes=minutos)

fila = [{'id': r['id'], **r['data']} for r in sb('GET', '/fila?select=id,data')]
status = {r['id']: r['data'] for r in sb('GET', '/status?select=id,data')}
desp = status.get('despachante', {})

def disparar(nome, motivo):
    url, tok = os.environ.get(f'FIRE_URL_{nome}'), os.environ.get(f'FIRE_TOKEN_{nome}')
    if not url or not tok: print(f'{nome}: sem token configurado'); return False
    if recente(desp, f'ultimo_{nome}', {'PRODUCAO': 120, 'PUBLICACAO': 50, 'ROTEIROS': 110}[nome]):
        print(f'{nome}: acionado há pouco, aguardando'); return False
    r = urllib.request.Request(url, method='POST', data=json.dumps({'text': f'Acionado pelo despachante: {motivo}'}).encode(),
        headers={'Authorization': f'Bearer {tok}', 'anthropic-version': '2026-10-21', 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(r, timeout=30) as f: print(nome, f.status, f.read()[:200])
    except Exception as e: print(nome, 'falhou', e); return False
    desp[f'ultimo_{nome}'] = AGORA.isoformat(); return True

mudou = False
# 1) Publicação: há vídeo aprovado esperando agendamento?
aprov = [d for d in fila if d.get('status') == 'video_aprovado']
pend_preview = [d for d in fila if d.get('status') == 'video_pronto' and any(not p.get('previewUrl') for p in d.get('publicar', []))]
if aprov or pend_preview:
    mudou |= disparar('PUBLICACAO', f'{len(aprov)} aprovado(s), {len(pend_preview)} sem prévia')
# 2) Produção: nada em produção e há roteiro aprovado (ou pendente há mais de 4 h)?
em_prod = [d for d in fila if d.get('status') == 'em_producao' and recente(d, 'inicioProducao', 20 * 60)] or \
          [s for s in status.values() if s.get('ativo') and recente(s, 'atualizadoEm', 3 * 60)]
prontos = [d for d in fila if d.get('status') == 'aprovado' or (d.get('status') == 'pendente' and not recente(d, 'desde', 1440) and not recente(d, 'criadoEm', 1440))]
if not em_prod and prontos:
    mudou |= disparar('PRODUCAO', f'{len(prontos)} roteiro(s) prontos para produzir')
# 3) Roteiros: fila abaixo do estoque (3 longos + 4 Shorts em aberto) ou ajuste pedido?
abertos = [d for d in fila if d.get('status') in ('pendente', 'aprovado', 'ajuste')]
longos = sum(1 for d in abertos if d.get('tipo') == 'longo'); shorts = sum(1 for d in abertos if d.get('tipo') == 'short')
pend = sum(1 for d in fila if d.get('status') == 'pendente')
if pend < 10 or any(d.get('status') == 'ajuste' for d in fila):
    mudou |= disparar('ROTEIROS', f'estoque {longos} longos / {shorts} Shorts')

desp['conferidoEm'] = AGORA.isoformat()
body = {'id': 'despachante', 'data': desp, 'updated_at': AGORA.isoformat()}
r = urllib.request.Request(f'{U}/rest/v1/status?on_conflict=id', method='POST', data=json.dumps(body).encode(),
    headers={'apikey': K, 'Authorization': f'Bearer {K}', 'Content-Type': 'application/json', 'Prefer': 'resolution=merge-duplicates,return=minimal'})
urllib.request.urlopen(r, timeout=30)
print('ok', 'acionou' if mudou else 'nada a fazer')
