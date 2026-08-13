# Alfa Agent v2.1 adapter mount point

The repository intentionally contains no trained weights.

After the trainer returns `RETURN_TO_OWNER.zip`, run from the repository root:

```bash
python scripts/install_trained_adapter.py /path/to/RETURN_TO_OWNER.zip
```

The installer accepts only a `PASS` artifact with the exact protocol, ActionRegistry,
contract hash, base model and pinned model revision used by this backend. It verifies
every adapter file and writes `runtime_manifest.json`. Existing adapters are backed up.

Then set `AGENT_PROVIDER=local_peft` and restart. `/api/agent/status` must report
`ready=true` and `release_status=PASS`. The deterministic pipeline remains available
when the adapter is absent or fails validation.
