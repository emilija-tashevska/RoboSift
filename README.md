# RoboSift

RoboSift scores recordings of a Franka Panda robot performing tasks. It checks whether the task finished, whether the action stayed visible, how the robot used its time and whether the recording is intact. Use the strongest episodes to build a training dataset.

## Open the app

On this Mac, double-click **Start RoboSift.command**. The app opens at [127.0.0.1:8765](http://127.0.0.1:8765/). The DROID-100 analysis and its replay clips are saved locally. You can also open **site/index.html** directly to present the homepage and saved report offline. Choose **Analyze a dataset**, leave **Explore DROID-100** selected, then click **Launch analysis**. The sample opens its saved results after a brief loading step, works offline and uses no API credits.

## A one-minute demo

1. Open the workspace. **Explore** shows every episode: filter by rating, outcome, score, visibility or duration, and copy the address to return to the same view. Open an episode, play it, then select a smaller camera to make it large. All three cameras stay on the same moment.
2. Select the yellow **Evidence** marker on the timeline to see the moment behind the model’s judgment. Click anywhere on the arm movement to jump there. Below it, the gripper line shows how far the gripper is closed, and **Show joints** adds the angle of each of the seven arm joints. The bundled DROID-100 recordings have these charts, imported datasets do not yet. Space plays or pauses, the arrow keys step one frame, and 1 to 3 pick the large camera.
3. Open **Compare takes** to see the original green-block placement next to a copy cut short before pickup. Each has its own automatically calculated assessment. Only original dataset episodes enter the training shortlist.
4. Use **Review assessment** if you disagree. An outcome correction immediately recalculates the score and stays in this browser. **Restore automatic** restores the model's judgment.
5. Open **Review** for the episodes that most need a human look. Press A to approve, R to reject with a reason, or S to skip. In Explore, **Send to review** adds the filtered episodes. Decisions stay in this browser, so use **Download backup** to keep a copy. They do not change scores.
6. Group episodes under **Collections**. In Explore, tick episodes or filter them, then choose **Add to a collection**. The same backup file includes collections.
7. Select **Export shortlist** to save episode IDs, scores and decisions, either for the open collection or for all Good, Excellent and approved episodes. In the local app, **Export training data** also builds the actual training dataset or sends it to Hugging Face.

## Import and scoring

On the hosted Site, choose **Analyze a dataset**, pick **Explore DROID-100**, **Link a Hugging Face dataset**, or **Open a dataset ZIP**, then **Launch analysis**. DROID opens its existing assessments. A new public link or ZIP opens an episode index with camera timings and unscored recordings. ZIP files are read in the browser. Pick **Score an episode** on the Explore page, or **Score this recording** on a supported unscored episode. Confirm the intended placement. The scoring server sends the task and sampled frames to OpenAI using the project’s server-side OPENAI_API_KEY secret. Scores and corrections are saved in that browser. The sample and shortlist export can be used without a key.

In the connected Python scoring workspace, choose **Analyze a dataset**. Select **Link a Hugging Face dataset** to paste a public link or **Open a dataset ZIP** to choose a ZIP containing a LeRobot dataset’s `meta/`, `data/` and `videos/` folders. The app stores uploads on the computer running the scoring workspace. With live OpenAI scoring enabled, it sends sampled images and task instructions to the configured model. The importer resolves the source revision, validates the DROID LeRobot v3 schema, reads episode metadata and arm signals, and cuts synchronized camera clips using each episode’s offsets. A repeat import of the same revision loads its saved report. This build accepts up to 500 episodes and 2 GB of source files.

Supported tasks include putting a single object in a container or placing it at a named destination such as a table or shelf. The report includes every source episode and gives a reason for each one outside coverage. The app counts leading and trailing still time from recorded arm state and checks continuity and sampled images for recording quality. A local Qwen3-VL 4B model reads six moments across three cameras plus larger final camera observations. It estimates the final object position and the proportion of sampled views showing both the gripper and the task object. For the pinned DROID-100 source, a gripper that stayed fully open throughout a continuous recording rules out a completed pick-and-release. The source-specific check uses the seventh state channel, verified against the wrist view at pickup and release. A clear miss gets Bad. An obscured outcome can receive Review.

Task completion contributes 50%, visibility 25%, use of time 15%, and recording quality 10%. Excellent begins at 85, Good at 50, and a failed task is capped at 49. These are prototype weights. The scores estimate usefulness from the recorded evidence. Downstream training performance has yet to be evaluated.

## Sensor readings

`site/sensors/` holds the gripper and joint readings of the 100 bundled episodes, one value per recorded frame. They come from the [original DROID-100 release](https://storage.googleapis.com/gresearch/robotics/droid_100/1.0.0/dataset_info.json), because the LeRobot copy has hand position instead of joint angles. `python extract_sensors.py` rebuilds them and stops if an episode’s length, task text or arm movement differs from the bundled report. They are for viewing only and do not affect scores.

## Export a training dataset

**Export training data** takes a collection, or every Good, Excellent and approved episode. Reviewer corrections count toward the rating. Episodes you rejected are always left out, and the dialog says how many episodes you approved, how many are rated Good or Excellent without your approval, and how many have neither. Download a standalone LeRobot v3 ZIP or enter a new Hugging Face dataset name such as `your-account/clean-placements`. The export includes selected camera frames in lossless H.264, actions, observations, task instructions and dataset statistics. The `robosift-selection.json` file maps the new episode IDs to the originals and records the scores, decisions, rejection reasons and collection name. Written notes are not included. Cleaning here means selecting complete episodes. Timing and visibility affect each score.

To publish automatically, enable **Send Good, Excellent and approved episodes to Hugging Face after scoring** when importing. Episodes you rejected earlier are left out. RoboSift creates a **new private dataset** under the chosen name. Provide a Hugging Face write token in the local dialog or use `hf auth login` in the same environment as the app. A token entered in the dialog stays in memory for that upload. Use an unused destination name. If the upload fails after repository creation, the local ZIP remains available. Retry the same selection and destination to continue if its private revision is unchanged.

## Use a live vision model

On a Mac, double-click **Start Live Scoring.command**. Enter the cumulative USD limit you want for this app and paste a dedicated OpenAI project key at the hidden prompt. The launcher opens a separate workspace at **http://127.0.0.1:8766** and keeps the key in memory until you close its terminal. Open the dataset chooser and select your own ZIP or a Hugging Face link to run a new assessment. The DROID sample always opens its saved analysis. [Create an OpenAI project key](https://platform.openai.com/api-keys)

Live mode sends the task instruction and sampled camera frames to GPT-4o mini. Each request reserves its maximum standard token cost before sending and settles against returned usage. Ambiguous charges stay reserved. The limit covers RoboSift requests through this ledger and carries over when you restart or change the cap. Other uses of the same API account have their own spending. Keep the ledger in the Mac’s Application Support/RoboSift directory to retain history. [Model and standard pricing](https://developers.openai.com/api/docs/models/gpt-4o-mini)

For a private workspace on an always-on server, follow the [Docker hosting guide](HOSTING.md). Enter the owner key and cumulative budget on the server. The static demo needs neither a key nor a backend.

## Runtime

The browser interface uses local HTML, CSS, JavaScript and H.264 clips. The local service uses Python, NumPy, Pillow, PyArrow, ffmpeg and llama.cpp. On this Mac the isolated Python environment, model and source cache sit in the workspace’s work folder. The default scorer processes clips on that machine. The live launcher selects OpenAI instead.

For a separate installation, use Python 3.9 or later and install ffmpeg with ffprobe. From the checkout, run:

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
export ROBOSIFT_PYTHON="$PWD/.venv/bin/python"
export ROBOSIFT_RUNTIME="$PWD/.runtime"
export ROBOSIFT_CACHE="$PWD/.cache"
```

Run `"$ROBOSIFT_PYTHON" server.py --open` to open the app. The bundled report, shortlist export, and training dataset export from a public source can be used before installing the vision model. Fresh analysis requires either the local model or live scoring. The launcher uses ROBOSIFT_RUNTIME for the local model directory when set. Place the llama.cpp executable and its libraries in a llama subfolder of that directory, alongside the parent directory’s Qwen3VL-4B-Instruct-Q4_K_M.gguf and mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf files. Set ROBOSIFT_CACHE for a custom dataset cache.

The camera footage is from DROID by Khazatsky et al. and the LeRobot DROID-100 release. The comparison clip is a shortened excerpt of episode 60. [DROID project](https://droid-dataset.github.io/) · [DROID-100](https://huggingface.co/datasets/lerobot/droid_100) · [Vision model](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct-GGUF) · [llama.cpp](https://github.com/ggml-org/llama.cpp)

## Build the hosted demo

Run `python3 build_site.py` to prepare the static site in `dist/`. It includes the bundled DROID-100 report, three camera views, comparison clips, browser-local corrections, and shortlist export. The hosted site opens on the product homepage. Dataset ZIP uploads, fresh scoring and Hugging Face publishing run in the Python workspace on your computer or private scoring server.

The underlying DROID recordings are by Khazatsky et al. and distributed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). RoboSift segments and re-encodes the recordings and shortens a copy of episode 60 for comparison. The gripper and joint readings in `site/sensors/` are extracted from the original release, converted to degrees and rounded (gripper to 1%, joints to 0.1°). [Original dataset and authors](https://droid-dataset.github.io/)
