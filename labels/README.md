# DROID-100 outcome labels

`droid_100.csv` has one row per episode of [lerobot/droid_100](https://huggingface.co/datasets/lerobot/droid_100) at revision `87301a2d2e99340e2010c9ef0f1d8e780b08aaf9`: 81 successes and 19 failures. The labels are for evaluating the scorer. The scorer must never read them.

| Column | Meaning |
|---|---|
| `episode` | `episode_index` in the LeRobot dataset |
| `outcome` | `success` or `failure`, taken from the folder name in `source_path` |
| `source_path` | Where the label comes from: the episode's folder in the original DROID recordings |
| `reward` | Highest `next.reward` in the episode, 0 or 1, read from the LeRobot dataset |
| `note` | Reason to doubt the label, if any |

## Compare a report with the labels

```sh
.venv/bin/python evaluate.py              # the bundled report
.venv/bin/python evaluate.py report.json  # another saved report of the same dataset revision
```

It reads saved files only and makes no model calls. Episode 42 is left out of the counts. To count it, empty `LEFT_OUT` in `evaluate.py` and update the expected output in `tests/test_evaluate.py`.

## Where the paths come from

The LeRobot dataset has no file paths. They were read from `episode_metadata/file_path` in the original [droid_100 release](https://storage.googleapis.com/gresearch/robotics/droid_100/1.0.0/dataset_info.json) (31 TFRecord files, read in file order). The first path that release lists is LeRobot episode 0, and so on. This order was checked: for all 100 episodes the length, the task text (blank in both for 54 episodes) and every `observation.state` value (hand position and gripper) are identical in both datasets.

## What to know before using them

- **Path and reward never disagree, but they are not two independent opinions.** The [published DROID conversion code](https://github.com/kpertsch/droid_dataset_builder/blob/8c3f83f3dfa490e670002886907f96914c5961a2/droid/droid.py) sets the final reward to 1 when the path contains `success`. If droid_100 was made the same way, which we have not confirmed, the reward is a copy of the path.
- **Nobody on this project has watched the 100 videos to confirm the labels.** They record how DROID filed each episode.
- **Episode 42 is doubtful.** It is filed as a success. A [community audit](https://huggingface.co/datasets/lerobot/droid_100/discussions/2) says the remote is dropped mid-motion. The label is left as filed.

Recordings and metadata are from DROID by Khazatsky et al., [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
