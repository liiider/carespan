"""仅供虚构评测，在明确指定 --download 时下载公开模型。默认离线校验，不访问工作库。"""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1] / '.carespan/m5/inference'
SERVER = 'llama-b13368-bin-macos-arm64.tar.gz'
BUILD = ('https://github.com/ggml-org/llama.cpp/releases/download/b13368/' + SERVER, SERVER,
         '615d610946ca893197d29d6fe4fced29db4a65aafc06c6883617902cdf8b066c')
MOE = ('unsloth/Qwen3.5-35B-A3B-GGUF',
       'bc014a17be43adabd7066b7a86075ff935c6a4e2',
       'Qwen3.5-35B-A3B-UD-IQ2_XXS.gguf',
       '2a809de317cfd49ac9130b95619ee6ac039a855e467015b3e996eb61af84718b')
QWEN = {
    '14': ('b466e1f8c07172155743e8e1307507d8a4f91fbd', [
        'a09ea5e7b1eafb1b30b241726c3cc3c905c96f14ad41e246ffa5f44e53904f68',
        '21b9457d079680d284e90ef69607c4b2d8ef64a09d4729cb7b5e1357bdba41ae',
        'c8d37006760a387a35216e070e6664d7da927f10be8eb870fef2e3d4833d9976']),
    '7': ('bb5d59e06d9551d752d08b292a50eb208b07ab1f', [
        'dfce12e3862a5283ccfb88221b48480e58745165de856439950d0f22590580db',
        '539cf93f78e887edea1c04e2d7d8cdaca9d01dae9c9025bcb8accbe29df3d72a']),
}


def sources(choice):
    if choice == 'server':
        yield BUILD
        return
    if choice == '35':
        repo, revision, name, digest = MOE
        yield f'https://huggingface.co/{repo}/resolve/{revision}/{name}', name, digest
        return
    revision, hashes = QWEN[choice]
    repo = f'Qwen/Qwen2.5-{choice}B-Instruct-GGUF'
    for i, digest in enumerate(hashes, 1):
        name = f'qwen2.5-{choice}b-instruct-q4_k_m-{i:05d}-of-{len(hashes):05d}.gguf'
        yield f'https://huggingface.co/{repo}/resolve/{revision}/{name}', name, digest


def fetch(url, name, digest, download):
    path = ROOT / name
    part = path.with_suffix(path.suffix + '.part')
    if not path.exists() and download:
        ROOT.mkdir(parents=True, exist_ok=True)
        print('下载', name, flush=True)
        for attempt in range(5):
            download_part = subprocess.run(['curl', '-qfsSL', '--proto', '=https', '--retry', '4',
                                            '--connect-timeout', '30', '--max-time', '3600',
                                            '-C', '-', '-o', str(part), url])
            if download_part.returncode not in (18, 28, 56) or attempt == 4:
                download_part.check_returncode()
                break
    h = hashlib.sha256()
    source = part if not path.exists() and download else path
    with source.open('rb') as stream:
        for block in iter(lambda: stream.read(4 << 20), b''):
            h.update(block)
    if h.hexdigest() != digest:
        raise RuntimeError('校验值不匹配，请检查 ' + name)
    if source != path:
        os.link(part, path)
        part.unlink()
    print('已核对', name, path.stat().st_size, flush=True)


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('choice', nargs='+', choices=['server', *QWEN, '35'])
    parser.add_argument('--download', action='store_true', help='下载所选服务器包或模型，约 18 MB、9 GB、4.7 GB、10.7 GB')
    args = parser.parse_args()
    for choice in args.choice:
        for item in sources(choice):
            fetch(*item, args.download)
