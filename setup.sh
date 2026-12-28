#!/usr/bin/env bash
# Installs Ollama and the two models. Meant for a GitHub Codespace with 4 cores.
set -e
command -v zstd >/dev/null || { sudo apt-get update -qq && sudo apt-get install -y -qq zstd; }
command -v ollama >/dev/null || curl -fsSL https://ollama.com/install.sh | sh
curl -s localhost:11434/api/version >/dev/null || { nohup ollama serve >/tmp/ollama.log 2>&1 & sleep 5; }
ollama pull qwen3:8b
ollama pull qwen3:4b
python -m unittest discover -s tests -t .
