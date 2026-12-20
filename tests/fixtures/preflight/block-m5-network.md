# Sample plan

- **Surfaces:** pipeline

## What this does

A small sample change to the pipeline.

## Technical detail

Detail below.

## Context

Nothing special.

## Steps

1. In `magpie/ping.py` add `import socket` and call `socket.create_connection((host, 443))`.

## Acceptance criteria

- [ ] `python3 -m unittest discover -s tests -t .` exits 0
