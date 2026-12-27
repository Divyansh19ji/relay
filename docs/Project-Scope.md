# Project scope | AI-powered event Q&A

**Draft for review · Version 1.1**
**Phase 1** · One conference or webinar at a time, with in-person and virtual attendees
**Access** · Shared link, QR code and embedded website chat

## 1. Purpose

Help moderators understand what the audience is asking, identify questions that can be answered together and surface issues that still need attention.

Phase 1 includes **AI-powered question categorization, duplicate detection and analysis**. The existing keyword-based prototype demonstrates the basic Q&A workflow. The AI capabilities below are requirements for the pilot and have yet to be implemented.

## 2. Live event workflow

1. The organizer reviews event categories, shares a link with virtual attendees and displays a QR code in the room.
2. Attendees select their attendance mode, submit questions with an optional name and upvote visible questions.
3. The system saves each submission immediately. AI assigns a category and checks for earlier questions with the same meaning.
4. The moderator reviews suggested duplicates side by side, confirms or rejects matches, and corrects categories. The moderator can split a group later.
5. The dashboard highlights common themes, the most requested topics and unanswered concerns. The moderator can open the original questions behind each summary.
6. The moderator posts a reply or marks a question as answered aloud. For a confirmed group, the moderator selects which questions the answer covers.
7. At closing, the organizer pauses submissions, reviews the AI-generated event summary and exports questions requiring follow-up.

## 3. Phase 1 deliverables

| Area | Deliverable |
|---|---|
| Audience access | Mobile-friendly feed, shared URL, QR code and website iframe. No attendee account required under the proposed pilot setup. |
| Organizer access | Private dashboard with event settings, moderation controls and AI review tools. |
| AI categorization | Interpret each question in context, assign one primary event category and flag uncertain cases for review. Preserve moderator corrections. |
| AI duplicate detection | Detect exact repeats and paraphrases within the event. Show matching questions together for moderator review. Preserve each original submission, vote count and answer status. |
| AI analysis | Group related concerns into themes, summarize what attendees want to know and highlight unresolved issues during and after the event. Link each finding to its supporting questions. |
| Prioritization | Search and filter by category, status or theme. Sort by votes, submission volume or time. |
| Moderation | Hide or restore questions, manage duplicate groups, publish replies, reopen questions and pause submissions and voting. |
| Reporting | Provide a downloadable event summary and a CSV with one row per visible submission, including question ID, timestamp, attendance mode, text, category, confirmed group ID, votes, reply and status. Include an unanswered-only export. |
| Delivery | Hosted HTTPS pilot, tested website embed, organizer guide and rehearsal with representative questions. |

## 4. How AI findings will be interpreted

Suggested categories are **Session content**, **Schedule**, **Resources**, **Technical help**, **Tickets & access**, **Venue & travel**, **Networking** and **General**. The pilot will process English questions.

| Audience question | Primary category | Duplicate review |
|---|---|---|
| Where can I download the slides? | Resources | First question |
| How do I get a copy of the presentation deck? | Resources | Suggest grouping with the first question |
| Will a recording be available? | Resources | Keep separate because it needs a different answer |

All three questions support the theme **Access to session materials**. If the moderator confirms the suggested match, the dashboard shows three submissions and two distinct requests. Answering the slides question leaves the recording question open.

Compute counts from stored records. Show submissions, distinct requests after confirmed grouping and votes separately. Count each ungrouped question as one request. Attendance figures measure questions by mode, not unique attendees. Exclude hidden questions from counts, summaries and exports. Recalculate results after moderation changes.

## 5. Proposed pilot acceptance criteria

| Test | Expected result |
|---|---|
| Cross-device submission | A phone on mobile data and a laptop on another network can submit to the same event. At least 95% of submissions appear on the dashboard within five seconds at the agreed pilot load, even while AI processing is pending. |
| Website embed | Attendees can submit, vote and read replies inside the event website. |
| AI categorization | On 100 previously unseen questions labeled by the organizer, at least 85 receive the agreed primary category automatically. Moderator corrections survive reprocessing. |
| Duplicate detection | On a separate labeled set of 50 paraphrase pairs and 50 distinct pairs, including similar topics with different requests, flag at least 40 of the 50 duplicates. At least 90% of flagged pairs must be true duplicates. No submission is deleted or merged without review. |
| AI analysis | In a rehearsal, the summary covers at least four of the five most frequent themes identified by reviewers. Every finding links to supporting questions, all counts match the dashboard and no hidden content appears. |
| Moderation and reporting | Attendees cannot perform organizer actions. A moderator can split a group and answer selected questions. The dashboard, summary and CSV reflect the updated status and totals. |
| Reliability | During an AI outage, questions remain available for manual review. Pending items retry when service returns. Restarting preserves submissions, votes, corrections, confirmed groups and answers. |

These targets are proposed for rehearsal. Performance has yet to be measured.

## 6. Safeguards and scope boundaries

Use HTTPS and restricted organizer access. Tell attendees who can see their submissions and how AI processes the text. Send only the information needed for analysis, excluding display names and browser identifiers. Treat question text as untrusted input. AI cannot publish answers, hide submissions or approve merges. Give moderators the ability to correct summaries before sharing them.

Agree on retention and deletion for stored questions, AI provider records, summaries and exports. Anonymous display omits the attendee’s name. Hosting logs may still contain connection information.

Potential later additions include multilingual analysis, sentiment analysis, direct Zoom or Teams integration and simultaneous event rooms. Phase 1 also excludes automated answers, private messaging, general group chat, video streaming and native mobile apps.

## 7. Decisions needed for estimates

| Decision | Impact |
|---|---|
| Peak audience, submissions per minute and event duration | Hosting, load testing and AI processing volume |
| AI provider, data handling requirements and spending limit | Model selection, privacy review and operating cost |
| Frequency of live summary updates | Moderator experience, latency and cost |
| Immediate publication or prior moderator approval | Staffing and moderation workflow |
| Open link or registered attendees only | Sign-in and integration requirements |
| Event date, website platform, hosting owner and retention period | Deployment, rehearsal and data management |

## 8. Delivery sequence

1. **Scope review** — confirm pilot assumptions and agree on categories, evaluation examples and success criteria.
2. **Phase 1 build** — implement all three AI capabilities alongside the attendee feed, moderator tools, reporting and hosted deployment.
3. **Rehearsal** — test the embed, AI quality, moderator corrections, outage recovery and expected traffic.
4. **Live pilot and review** — run the event, export follow-up questions, and review AI accuracy, moderator workload and operating cost.

Budget and schedule remain open pending the decisions in section 7.
