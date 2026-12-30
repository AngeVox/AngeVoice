"""Container stderr relay. Only collapse the exact, process-wide ggml notice."""
import sys

NOTICE = b"ggml_cuda_graph_set_enabled: disabling CUDA graphs due to GPU architecture"


def forward(source, target):
    seen = False
    continuation = False
    while chunk := source.readline(65536):
        complete = chunk.endswith(b"\n")
        if not continuation and complete and chunk.rstrip(b"\r\n") == NOTICE:
            if seen:
                continue
            seen = True
        target.write(chunk)
        target.flush()
        continuation = not complete


if __name__ == "__main__":
    forward(sys.stdin.buffer, sys.stdout.buffer)
