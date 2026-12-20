"""Só para os testes: uma chave descartável, para montar publicações assinadas sem a chave de verdade."""
import base64
import hashlib
import json
import secrets


def _primo(bits):
    while True:
        n = secrets.randbits(bits) | (3 << (bits - 2)) | 1
        if any(n % p == 0 for p in (3, 5, 7, 11, 13, 17, 19, 23, 29, 31)):
            continue
        d, r = n - 1, 0
        while d % 2 == 0:
            d, r = d // 2, r + 1
        for _ in range(24):
            x = pow(secrets.randbelow(n - 3) + 2, d, n)
            if x in (1, n - 1):
                continue
            for _ in range(r - 1):
                x = x * x % n
                if x == n - 1:
                    break
            else:
                break
        else:
            return n


def chave(bits=1024, e=65537):
    """(N público, D privado)"""
    while True:
        p, q = _primo(bits // 2), _primo(bits // 2)
        if p != q and (p - 1) % e and (q - 1) % e:
            return p * q, pow(e, -1, (p - 1) * (q - 1))


def manifesto(versao, arquivos, n, d):
    """O mesmo arquivo que build/assinar.sh faz. arquivos: {nome: bytes}"""
    dados = json.dumps({"versao": versao, "arquivos": {
        nome: {"sha256": hashlib.sha256(b).hexdigest(), "tam": len(b)} for nome, b in arquivos.items()}}, sort_keys=True)
    k = (n.bit_length() + 7) // 8
    r = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(dados.encode()).digest()
    bloco = b"\x00\x01" + b"\xff" * (k - len(r) - 3) + b"\x00" + r
    sig = pow(int.from_bytes(bloco, "big"), d, n).to_bytes(k, "big")
    return json.dumps({"dados": dados, "assinatura": base64.b64encode(sig).decode()}).encode()
