# Gyroflow Auto — by Paroneto

Pluga o cartão da **GoPro** ou da **DJI O4 Pro** → copia → junta os arquivos cortados → estabiliza no Gyroflow. Sozinho.

## ⬇️ Baixar

**[Página de download → escolha Mac ou Windows](https://github.com/yuriparonetto-cyber/gyroflow-auto/releases/latest)**

| Seu computador | Arquivo |
|---|---|
| Mac com chip Apple (M1–M4) | `GyroflowAuto-…-Mac-AppleSilicon.dmg` |
| Mac Intel | `GyroflowAuto-…-Mac-Intel.dmg` |
| Windows 10 / 11 | `GyroflowAuto-…-Windows-Instalador.exe` |

Precisa ter o [Gyroflow](https://gyroflow.xyz/download) instalado antes (qualquer versão).

## Como instalar

- **Mac:** abra o `.dmg` e arraste o Gyroflow Auto para Aplicativos. Na primeira vez:
  Ajustes do Sistema > Privacidade e Segurança > "Abrir Mesmo Assim".
- **Windows:** abra o instalador. Se aparecer "O Windows protegeu o computador":
  Mais informações > Executar assim mesmo.
- Depois de instalado, as atualizações aparecem dentro do próprio app.

## Painel

Um painel escuro mostra tudo ao vivo: se está ligado, o vídeo que está estabilizando (com % e quanto falta), a fila, o último evento, o total de vídeos estabilizados e a atividade. A suavidade (30%, 60% padrão, 80%), o "Refazer cartão plugado" e o "Aplicar cor" ficam a um clique. Quando chega um evento novo, a pergunta aparece no próprio painel.

Também no painel: **Fila** (ver e remover o que está sendo estabilizado), **Novo evento / Pasta antiga** (escolher para onde vão os próximos cartões) e **Estabilizar pasta** (os brutos ficam guardados em `<Evento>/BRUTOS`).

## O que ele faz

- Copia os vídeos novos para um cache (nunca estabiliza direto do cartão).
- Junta os arquivos que a O4 corta no meio, só quando tem certeza.
- Estabiliza na mesma resolução e fps da gravação, em MP4 H.265 10-bit, mantendo o Log e os metadados.
- Salva em `Filmes/Gyroflow Auto/<Nome do Evento>/` (Windows: `Vídeos/Gyroflow Auto`), fora do iCloud/OneDrive, e lembra o que já foi feito. Dá para trocar a pasta no painel ("Salva em › Trocar"), inclusive para um HD externo.
- Só pergunta o nome do evento quando o evento é novo.
- Ajustes no estilo do HyperSmooth do Quik: nivelamento de horizonte, uniformidade, velocidade de corte, corte estático, correção de lente e proporção de imagem. Trocou e quer refazer um cartão já feito? Opções → **Refazer o cartão plugado** (só quando você pede).
- Cor (LUT + look FUJI CLÁSSICO 50%) **só quando você pede**.

> A versão Windows ainda está em teste. Se der erro, mande o arquivo `%LOCALAPPDATA%\GyroflowAuto\GyroflowAuto.log`.

Feito por Yuri Paroneto

## Novidades da 2.2 (atualizada)
- Janela única estilo editor: projeto e vídeos à esquerda, visor no centro, ajustes à direita.
- **Prévia estabilizada ao vivo** no visor (como a tela do Gyroflow), sem exportar.
- Visor com prévia leve (toca liso) e linha do tempo com Início/Fim arrastáveis; "Exportar trecho" nos vídeos prontos.
- Remove sozinho o início e o fim parados (decolagem/pouso) pelo giro.
- Arraste vídeos, pastas ou o cartão para a janela ou para o ícone do app.
- Cor opcional ("Exportar com cor"), com código próprio: exposição, balanço de branco (Kelvin/Tint), contraste, altas, fade, saturação e look Fuji Clássico.

## Novidades da 2.1
- Brutos copiados direto para `<Evento>/BRUTOS` (aparecem na hora, antes de estabilizar).
- Fila com rolagem, **Pausar / Retomar** (o render congela e continua de onde parou) e **Cancelar tudo**.
- Contador de vídeos do projeto atual, com **Limpar**.
- **Atualização pelo próprio app**: aparece "Nova versão disponível" no painel → Atualizar.
  (Quem tem a 2.0 precisa baixar e instalar esta versão uma vez; daí em diante atualiza pelo botão.)
- O computador não entra em repouso enquanto copia/estabiliza.
- Acha o Gyroflow em qualquer versão (App Store, .dmg/.zip do site/GitHub, instalador, portátil, Microsoft Store) — ou escolha manualmente no painel.
- Várias correções de estabilidade (fila travada em "removendo", cópia interrompida, registro, Windows).
