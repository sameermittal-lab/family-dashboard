# Loaded automatically by app servers that browser tests start (PYTHONPATH points
# here), so the server under test is offline and deterministic.
import netguard

netguard.install()
