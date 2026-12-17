# Takecheck

Takecheck scores Franka Panda demonstration recordings to help you choose episodes for fine-tuning.

## Open the app

On this Mac, double-click **Start Takecheck.command**. The app opens at [127.0.0.1:8765](http://127.0.0.1:8765/). The DROID-100 analysis and its replay clips are saved locally. You can also open **site/index.html** directly to present the saved report offline. New dataset imports use the local app.

## A one-minute demo

1. Open the DROID-100 report. Play the selected episode, then switch from an exterior camera to the wrist view at the same point in the recording.
2. Click the timestamp beside **Completion evidence** to inspect the model’s judgment. The movement trace also lets you seek.
3. Open **Compare takes** to see the original green-block placement next to a copy cut short before pickup. Each has its own automatically calculated assessment. Only original dataset episodes enter the training shortlist.
4. Use **Review assessment** if you disagree. An outcome correction immediately recalculates the score and stays in this browser. **Restore automatic** restores the model's judgment.
5. Select **Export shortlist** to save the Good and Excellent episode IDs, their scores, and the exact source dataset revision.

## Import and scoring

Paste a public Hugging Face dataset link into **Analyze dataset**. The importer resolves the source revision, validates the DROID LeRobot v3 schema, reads episode metadata and arm signals, and cuts synchronized camera clips using each episode’s offsets. A repeat import of the same revision loads its saved report. This build accepts up to 500 episodes and 2 GB of source files.

The first supported task is placing a single object into a container. The report includes every source episode and gives a reason for each one outside coverage. The app counts leading and trailing still time from recorded arm state and checks continuity and sampled images for recording quality. A local Qwen3-VL 4B model reads six moments across three cameras plus larger final camera observations. It estimates the final object position and the proportion of sampled views showing both the gripper and the task object. For the pinned DROID-100 source, a gripper that stayed fully open throughout a continuous recording rules out a completed pick-and-release. The source-specific check uses the seventh state channel, verified against the wrist view at pickup and release. A clear miss gets Bad. An obscured outcome can receive Review.

Task completion contributes 50%, visibility 25%, use of time 15%, and recording quality 10%. Excellent begins at 85, Good at 50, and a failed task is capped at 49. These are prototype weights. The scores estimate usefulness from the recorded evidence. Downstream training performance has yet to be evaluated.

## Runtime

The browser interface uses local HTML, CSS, JavaScript and H.264 clips. The local service uses Python, NumPy, Pillow, PyArrow, ffmpeg and llama.cpp. On this Mac the isolated Python environment, model and source cache sit in the workspace’s work folder. An imported clip is sent only to the local vision service.

For a separate installation, create a Python environment with the packages in requirements.txt and install ffmpeg. Set TAKECHECK_PYTHON to the environment’s Python executable. The launcher uses TAKECHECK_RUNTIME for the local model directory when set. Place the llama.cpp executable and its libraries in a llama subfolder of that directory, alongside the parent directory’s Qwen3VL-4B-Instruct-Q4_K_M.gguf and mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf files. Set TAKECHECK_CACHE for a custom dataset cache.

The camera footage is from DROID by Khazatsky et al. and the LeRobot DROID-100 release. The comparison clip is a shortened excerpt of episode 60. [DROID project](https://droid-dataset.github.io/) · [DROID-100](https://huggingface.co/datasets/lerobot/droid_100) · [Vision model](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct-GGUF) · [llama.cpp](https://github.com/ggml-org/llama.cpp)

## Build the hosted demo

Run `python3 build_site.py` to prepare the static site in `dist/`. It includes the bundled DROID-100 report, three camera views, comparison clips, browser-local corrections, and shortlist export. The live importer and vision model run in the local Python app.

The underlying DROID recordings are by Khazatsky et al. and distributed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Takecheck segments and re-encodes the recordings and shortens a copy of episode 60 for comparison. [Original dataset and authors](https://droid-dataset.github.io/)
