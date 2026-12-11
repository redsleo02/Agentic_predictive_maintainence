"""Time-series language model (TSLM) track: our sensor data for OpenTSLM.

    telemetry + known failures -> windows.py  labelled four-week windows
                               -> export.py   TimeNet dataset (standard TimeF format)
                               -> opentslm.py OpenTSLM training samples (text + numbers)

There is no model yet, and nothing in the product depends on this package. What is missing
and how to continue: docs/timenet.md.
"""
