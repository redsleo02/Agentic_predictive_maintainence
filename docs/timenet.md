# TimeNet export and the path to OpenTSLM

**Status:** our sensor data is exported in [TimeNet](https://docs.timenet.ai/) format and as
[OpenTSLM](https://github.com/StanfordBDHG/OpenTSLM) training samples. **No OpenTSLM model is
trained or connected**, and nothing in the product depends on this.

```bash
cd backend
uv sync --extra timenet
uv run apm timenet
```

This needs a simulated fleet (`apm simulate`) and takes about 15 seconds. It writes:

| Output | Content |
| --- | --- |
| `data/timenet/aerocomp/compressor-faults/1.0.0/` | the TimeNet dataset |
| `data/opentslm/{train,validation,test}.jsonl` | the same windows as OpenTSLM samples |

Both are in `data/` and not in Git. To read the dataset:

```python
from timenet import TimeNet
TimeNet(sources=["data/timenet"]).load("aerocomp/compressor-faults@1.0.0").describe()
```

## The dataset

| TimeNet term | Here |
| --- | --- |
| Record | one machine over 28 days, hourly; a new window every 7 days |
| Signals | 10 to 12 sensors with units; a missing value means the machine stood still |
| Classification task | which faults are developing at the end of the window (8 faults or `NONE`) |
| Scalar prediction task | days until the breakdown (only windows with a fault) |
| Annotations a model sees | compressor type, rated power |
| Annotations kept from the model | `fault developing` and `breakdown` periods (the truth) |

- **Split by machine** (34 train, 8 validation, 8 test of 50), so no machine is in two splits.
- **Unclear windows are left out:** machine standing still, a fault that fails only after 30
  days, or a fault that starts within the next 30 days.
- **Healthy windows** are limited to two per fault window.
- **No customer names, sites or serial numbers** are exported.

Demo fleet (seed 2): 819 windows, 273 of them with a fault.

## Code

| File (`backend/src/apm/tslm/`) | Job |
| --- | --- |
| `windows.py` | cut and label the windows, split the machines |
| `export.py` | build and store the TimeNet dataset |
| `opentslm.py` | build prompts and samples, read a model's answer; `load_model` is a placeholder |

`timenet` is pinned to 0.12.0: it is pre-release, and its online docs already describe a newer
version.

## Next steps for OpenTSLM

1. **More data.** Four of the eight faults have 10 or fewer training windows, and validation
   lacks all four. Simulate more fleets (other `--seed` values) and combine them.
2. **Reasoning texts.** OpenTSLM learns best from explanations; our samples contain only the
   answer. The diagnosis agent could write them for the training machines.
3. **Train on a GPU.** Fine-tune a small model (for example Llama 3.2 1B or Gemma 3 270M) on
   `train.jsonl`. It needs `opentslm` and `torch` (Python 3.12 or newer) in an environment of its
   own, and a Hugging Face account for the base model. Add OpenTSLM's end-of-text token to each
   answer.
4. **Test it** on `test.jsonl` against the ML model and the diagnosis agent on the same windows.
   Connect it only if it adds something.
5. **Connect it:** implement `load_model` and give the diagnosis agent the model's answer as an
   extra opinion, next to the ML model's.

To publish the dataset on TimeNet, it also needs a license (now `NONE`), a public download and a
connector with a dataset card.
