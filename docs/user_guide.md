# Red flag workbench: user guide

The workbench turns a red flag from an AML alert or advisory into a tested, approved **red flag card**. You make two decisions:

- what the red flag **means**: a plain sentence with numbers you can change;
- whether the system **behaves** as you expect on a few example cases.

You never read or write code. Everything happens in your web browser, on your own Mac.

## Before you start

- A Mac (macOS) with the project folder on it.
- `uv`, the tool that manages Python for this project. If `uv --version` prints nothing in Terminal, install it once from <https://docs.astral.sh/uv/>.
- An API key for the AI model your organization uses (for example OpenAI).
- About 15 minutes per red flag, plus the time the automatic check takes.

## Starting the app

The app is started from Terminal with one command.

**First time only**, in the project folder:

```bash
uv sync
```

**Every time:**

```bash
uv run redflag-sim app
```

1. The first time, Terminal asks for your API key. Paste it and press Enter. Nothing appears while you paste; that is normal. The key goes straight into your Mac's Keychain and is never shown again. Press Enter without a key to skip, and add it later under **Settings**.
2. Your browser opens the workbench.
3. Leave the Terminal window open while you work. To stop the app, press **Ctrl+C** in Terminal or close the window.

If the browser says "Please open the app from the launcher", the page was opened some other way (for example from a bookmark). Run `uv run redflag-sim app` again. If the app is already running, the command reopens it instead of starting a second copy.

## Step by step

1. **Settings** (optional): replace your API key, choose another model, or enter the model's prices so that cost estimates can be shown. The page shows a key only as *set* or *not set*.
2. **Add red flags**: paste the text of the red flags, or upload the advisory as a PDF, and click **Read**. The page shows how long it will take and roughly what it will cost.
3. **Triage**: each red flag gets one of three outcomes:
   - a **draft card**, when it can be tested with bank data;
   - **left out**, with the reason, when the AI is confident the data cannot show it (for example when it depends only on who physically made a deposit);
   - a **question**, when the AI is unsure: "Could this red flag show up in a customer's transactions or account details?" Answer **Yes** to draft a card, or **No** to leave it out.

   If you disagree, click **It can be tested: draft a card** on a red flag that was left out, or **Leave this red flag out** on a draft.
4. **Meaning**: read the sentence. Each number has a short reason next to it, and you can change it. You also answer three kinds of short questions:
   - **Which transactions count.** For each condition that counts or adds up transactions, a checklist shows the kinds of transactions in plain words, for example "Which money leaving the account counts as moving on?" with *wires sent*, *cash withdrawals*, *ATM withdrawals* and *person-to-person payments* ticked, and *card purchases* and *bills and rent* left unticked. Some conditions count "the same transactions as condition 1".
   - **Firm or roughly.** For each number: "Is 80% a firm line, or roughly 80%?" A firm line is exact (the $10,000 currency transaction report amount always is). If it is only roughly that value, say how close is close enough, for example 5 points. Close to a "roughly" number, either result counts as right, and the test data is never made right at that edge.
   - **How days are counted**: *counted by calendar date* (Monday to Sunday is 7 days), or *counted from the exact time* (Monday 5 pm to the next Monday 5 pm). Durations are always shown in days, for example "7 days" or "5 days and 15 hours"; hours appear only for less than a day.

   Click **Save changes** after answering. When the sentence says what the red flag means, click **confirm**. The confirm button stays greyed out while a question is unanswered; red flags added before these questions existed ask them here before you can run the check or approve.
5. **Run the check**: click **Run the check**. The system writes example cases and a detector, then tests the detector:
   - on dozens of variations just inside and just outside every number in the sentence;
   - on ordinary bank activity, where it must stay silent.

   You can leave the page; the check keeps running.
6. **Edge questions** (first, when there are any): cases right at the edge of the red flag that its wording does not settle. A typical one: "the first deposit is on Monday at 17:00 and the last on Saturday at 08:00; that is 6 calendar days, but only 4 days and 15 hours apart. Should this still count as within 5 days?" Answer **Yes** or **No**, or **Leave this case out**. If your answer changes what the red flag means, the app first says "This answer changes what the red flag means, so the check will run again." and asks you to confirm. After the new check, the examples you already agreed with are kept when they did not change; you answer only the new or changed ones.
7. **Review examples**: up to eight short examples, each marked **Flagged** or **Not flagged**. The highlighted (★) transactions are the ones that decided it. Answer each one:
   - **Agree**: the result is right.
   - **Disagree**: say whether the result should be the opposite, or which number is wrong. The card is updated and must be checked again.
   - **Not sure**: approval waits until you answer.
8. **Approve**: the page shows what you are approving and anything still missing. When nothing is missing, click **Approve this red flag**. Your name, the time, the card version and the detector's fingerprint are recorded.
   - **Download the evidence pack** gives your model-risk team a zip with everything that was tested and answered.

## Trying it out

On **Home**, open *Try it with the two example red flags* and click **Load the example red flags**. This adds a cash structuring card and a funnel account card as drafts, so you can walk through every step.

## Good to know

- **Changing a card after approval** creates a new version. It must be checked and approved again before it can be used.
- **Round and near-round amounts.** On **Meaning**, a rule can be "a multiple of" an amount (e.g. $100). As soon as you choose it, a **Near-round tolerance** box appears: 0 means exactly round, and 5 means within 5% of the step (±$5 for $100). Save both together.
- **Deleting a red flag / starting over.** On **Home**, open *Delete … / start over* under a red flag, tick **Yes, delete it**, then click **Delete**. This removes its card, examples, detector, check results and answers (a short "deleted" note stays in the audit trail). To start over, add the red flag again on **Add red flags**. On **Triage**, *Remove this red flag* does the same for an entry, including ones that never got a card.
- **Nothing leaves your Mac except what is sent to the AI model.** The app listens only on your own computer. It sends no usage statistics, and code written by the AI runs in a macOS sandbox without network access.
- **Technical details** shows the detector and the full test table. It is for specialists; you do not need it to approve.
- **If a check fails or the app stops**, nothing is lost. Start the check again from **Run the check**.
- **If a page says "This app has encountered an error"**, the details are not shown on the page (they can contain your data). They are written to `~/Library/Application Support/redflag-sim/logs/app.log` (the previous run's log is `app.log.1`). Send that file, or the last lines of the Terminal window, to whoever supports the app.
