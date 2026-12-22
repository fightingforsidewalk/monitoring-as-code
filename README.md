# monitoring-as-code

Monitoring kept as code in JSON files, for Axiom, Datadog and Cloudflare Logpush: one script
per service compares the files with the live account and creates or updates whatever differs.
Bash and the Python standard library, nothing to install.

This README leads with the lessons, because they are worth more than the scripts. Each one
was checked against the vendor's current documentation on **2026-12-22** and carries its
status, the page, and what the page says. Where the documentation does not confirm a lesson,
the row says so, and the lesson is not asserted.

**What has and has not been run.** Every script here is tested against simulated APIs on the
machine that runs the tests. None has been run against a live Axiom, Datadog or Cloudflare
account from this repository. The Axiom lessons come from running this approach for real
elsewhere; the Datadog lessons come from one trial, and say for each point whether it was
observed, read or inferred.

The simulated APIs prove the scripts, not the queries: a simulated API stores a query and
never runs it. Each query is run in the vendor's editor before the first apply that carries
it, with a control that should return rows and one that should return none, and the date is
recorded (see [Drills](#drills)).

- [Lessons: Axiom](#lessons-axiom)
- [Lessons: Cloudflare Logpush](#lessons-cloudflare-logpush)
- [Lessons: Datadog, from one trial](#lessons-datadog-from-one-trial)
- [The approach](#the-approach) · [The alerts](#the-alerts-few-and-broad) ·
  [Drills](#drills)
- [The files](#the-files) · [Logpush](#logpush) · [Datadog](#datadog) ·
  [A second example: a daily checker](#a-second-example-a-daily-checker)
- [Running it](#running-it) · [Secrets](#secrets) · [Tests](#tests) ·
  [Releases](#releases) · [Licence](#licence)

To take this into a repository of your own, read [ADOPT.md](ADOPT.md).

## Lessons: Axiom

Status is one of **confirmed** (the page says it), **changed** (the page says something
different, given here) or **not confirmed** (the documentation does not say, as of the date).
A fourth mark, **observed in use** with its date, is a lesson seen while running this
approach that the documentation does not state; where the documentation says something
different, the row gives both. All rows were checked on 2026-12-22.

| # | Lesson | Status | Page | What the page says |
| --- | --- | --- | --- | --- |
| A1 | A match monitor's query may use only a few operators: no `summarize`, no `mv-expand`. | **changed**: the list is longer than five | <https://axiom.co/docs/monitor-data/match-monitors> | Thirteen tabular operators are allowed: `extend`, `extend-valid`, `lookup`, `parse`, `parse-kv`, `project`, `project-away`, `project-keep`, `project-rename`, `project-reorder`, `redact`, `union`, `where`. "Don't use aggregations in your query." A match monitor runs every minute and reports up to nine matching events per run. |
| A2 | `mv-expand` takes no alias. | **confirmed** by the syntax, not in words | <https://axiom.co/docs/apl/tabular-operators/mv-expand> | The syntax is `mv-expand [kind=bag\|array] [with_itemindex=IndexFieldName] FieldName [to typeof(Typename)] [, ...] [limit Rowlimit]`. There is no `Name = FieldName` form; rename afterwards with `extend` or `project`. |
| A3 | The free plan allows three monitors, so fold several sources into one monitor (`countif` per source, then the minimum) and do not spend one each. | **confirmed** | <https://axiom.co/docs/reference/limits> | Monitors: 3 on the Personal plan, 500 (a soft limit) on Axiom Cloud. |
| A4 | A threshold monitor on a one-row, several-column table judges the first column only. | **not confirmed** in the documentation as of 2026-12-22; the page says otherwise | <https://axiom.co/docs/monitor-data/threshold-monitors> | "If your query returns a table, the monitor enters the alert state if any numeric values in the table cross the threshold." Either reading leads to the same rule: **produce one number**. The generated silence query here ends in one row with one column. |
| A5 | In APL a not-equal test on a missing field is true, so guard optional fields with `isnotempty()`. | **confirmed** | <https://axiom.co/docs/apl/data-types/null-values>, <https://axiom.co/docs/apl/scalar-functions/string-functions/isnotempty> | "Applying the inequality operator to a null value and a non-null value yields `bool(true)`." `isnotempty` "returns true if the argument isn't an empty string and isn't null". |
| A6 | The API leaves false booleans out of what it returns, and echoes `uid`, `createdAt`, `updatedAt` and `version` with a dashboard. | **confirmed** | <https://axiom.co/docs/openapi/v2.json>, <https://axiom.co/docs/restapi/endpoints/getDashboard> | The v2 specification carries its omitted-when-empty mark ninety times. A dashboard is returned wrapped, with its `uid`, `version` and timestamps beside the document. |
| A7 | A chart edited in the UI comes back with `modified` and fixed start and end times. | **not confirmed** in the documentation as of 2026-12-22 | <https://axiom.co/docs/schemas/dashboard.json> | The published schema lists none of these on a chart. The comparison here ignores `modified`, `startTime` and `endTime` on a chart; the last two names are this repository's reading and have not been seen on a live answer. |
| A8 | A view's update does not run its query; a monitor's creation does. | view: **not confirmed** in the documentation as of 2026-12-22; monitor: **confirmed** | <https://axiom.co/docs/restapi/endpoints/updateView>, <https://axiom.co/docs/restapi/endpoints/createMonitor>, <https://axiom.co/docs/restapi/endpoints/updateMonitor> | Monitor creation: "Axiom runs the monitor's query once before saving it and rejects the request if the query fails, for example because it's invalid or references a dataset that doesn't exist." Monitor update: "Axiom runs the new query once before saving". The view page does not say whether the query is run. |
| A9 | Updating a view, or creating or updating a monitor, needs query permission for the token on everything the query reads, as well as permission on the object. A token's dataset and view access is set when the token is made, so a new view means a new token. | view: **confirmed**; monitor update: **observed in use, 2026-12-22**, where the documentation states no such condition; monitor creation: **not confirmed** as of 2026-12-22; the token: **confirmed** | <https://axiom.co/docs/restapi/endpoints/updateView>, <https://axiom.co/docs/restapi/endpoints/createView>, <https://axiom.co/docs/restapi/endpoints/createMonitor>, <https://axiom.co/docs/restapi/endpoints/updateMonitor>, <https://axiom.co/docs/reference/tokens> | View update: "403: You don't have query access to the view's current or new datasets." View creation: "403: You don't have query access to a dataset that `aplQuery` references." The two monitor pages list 400 "Bad request" with no reason given, and no 403. Observed in use, 2026-12-22: updating a monitor whose query reads a view the token was not given is refused with 400 "you do not have query permission on the specified datasets", not 403; querying such a view answers 400 "unable to find dataset", so what a token may not query is hidden from it. The tokens page: "After creating an API token, you can’t change the privileges assigned to that API token."; a custom token is given views one at a time ("click **Add view** to grant the token access to specific views"). A plan here prints a note under each view it would create (see [Running it](#running-it)). |
| A10 | Time-series legends sit in `query.queryOptions.aggChartOpts`, a JSON string the published schema does not list. | schema: **confirmed** (it lists `queryOptions` and not that field); the field itself: **not confirmed** as of 2026-12-22 | <https://axiom.co/docs/schemas/dashboard.json> | The validator here takes that one field out before the schema check, and nothing else. |
| A11 | Logpush can tell Axiom to take each record's time from a field, with `timestamp-field=...` on the ingest address. Without it, `_time` is the upload time and lines arrive in lumps. | **confirmed** | <https://axiom.co/docs/restapi/endpoints/ingestToDataset> | "`timestamp-field`: The name of the field to use as the timestamp. If not specified, the timestamp will be the time the event was received by Axiom." A second parameter, `timestamp-format`, gives the field's format. Whether a millisecond integer such as `EventTimestampMs` is read without it is not confirmed in the documentation as of 2026-12-22. |
| A12 | Axiom is reached from Logpush as an HTTP destination. | **changed**: Axiom's own guide describes another route | <https://axiom.co/docs/apps/cloudflare-logpush>, <https://axiom.co/docs/restapi/endpoints/ingestIntoDataset> | Axiom's guide installs an Axiom app that creates the jobs itself with a Cloudflare token of yours, and lists an Enterprise account as a prerequisite. It does not describe a hand-made HTTP destination. The ingest reference now calls `api.axiom.co/v1/datasets/<name>/ingest` a legacy endpoint and prefers the edge deployment's own domain with `/v1/ingest/<name>`. |
| A13 | A query that names an end of time and no start, such as `where _time < ago(5m)`, runs over all time. The editor's range control reads "Set in query" and the range chosen there is ignored. Binned by the minute, the query is refused ("Cannot split into more than 11000 buckets"); with no bin, nothing refuses it. Renaming the binned column does not help. **Rule: any query that compares `_time` with `ago()` or `now()` begins with its own start bound.** | **observed in use, 2026-12-22**; the control's label is **confirmed**, and the rest is not in the documentation | <https://axiom.co/docs/query-data/query-editor> | "When you set the time range in APL, for example with `where _time >= ago(1d)`, the time range selector displays **Set in query**. Remove the time filter to use the selector again." The page does not say what range a query with an end and no start runs over, and no page read gives the refusal's wording. The validator here refuses such a query in a view, a monitor or a chart (rule `time-bound`; see [The files](#the-files)). |
| A14 | The editor allows 11,000 buckets a query, so a chart binned by the minute fails once the dashboard's range passes about a week: 11,000 minutes is 7 days, 15 hours and 20 minutes. Bin by the hour, or bound the query's range. | the limit: **observed in use, 2026-12-22**, in the refusal A13 quotes; the chart case: **by arithmetic from that limit, not observed**; **not confirmed** in the documentation as of 2026-12-22 | <https://axiom.co/docs/reference/limits>, <https://axiom.co/docs/apl/scalar-functions/rounding-functions/bin> | The limits page's table of query limits has a row "Histogram buckets: 100", does not say what that row counts, and gives no figure of 11,000. The `bin` page gives no maximum. The lines-per-minute chart of `examples/config/` is binned by the minute; its dashboard opens on one hour. |
| A15 | A view's own time bound, read through a `union`, does not take over the reading query's range: the reader's range control stays live. | **observed in use, 2026-12-22**; the documentation is silent | <https://axiom.co/docs/query-data/views>, <https://axiom.co/docs/apl/tabular-operators/union-operator> | Neither page speaks of a time range. The views page says only: "You can reference views in queries, dashboards, and monitors in the same way you reference datasets." |

## Lessons: Cloudflare Logpush

Checked on 2026-12-22. Each Cloudflare page gives its own last-modified date, shown here.

| # | Lesson | Status | Page (last modified) | What the page says |
| --- | --- | --- | --- | --- |
| C1 | Does Logpush for Workers need a paid Workers plan? | **yes, confirmed** | <https://developers.cloudflare.com/workers/observability/logs/logpush/> (2026-10-12), <https://developers.cloudflare.com/logs/logpush/> (2026-11-20), <https://developers.cloudflare.com/workers/platform/pricing/> | "This product is available on the Workers Paid plan." "Workers Logpush is only available on the Workers Paid plan." Logpush as a whole is listed as available on Free, Pro, Business and Enterprise; the Workers dataset is the exception and is priced per request log delivered. The same page now points new integrations to OpenTelemetry export. |
| C2 | Cloudflare's destination validation uploads a test record with none of your fields; expect it at each validation. | **confirmed** for HTTP destinations; the count is not stated | <https://developers.cloudflare.com/logs/logpush/logpush-job/enable-destinations/http/> (2026-12-08) | The destination must accept "a gzipped `test.txt.gz` with content as `{"content":"test"}`". How many are sent is not stated. One trial saw two arrive at Datadog at set-up (L1.7 below). |
| C3 | A plan allows a fixed, small number of jobs per dataset. | **changed** | <https://developers.cloudflare.com/logs/logpush/> (2026-11-20) | The limit is now "generally 1,000" jobs on each dataset, on every plan. "Existing Enterprise customers may retain a default limit of four jobs per dataset." At the limit the API answers `creating a new job is not allowed: exceeded max jobs allowed`. So the limit is a fact about your account: `jobs.json` states it, and the scripts check it before adding a job. |
| C4 | A paused job sends nothing, and that is not the same as taken down. | **confirmed**, and worse than it sounds | <https://developers.cloudflare.com/logs/logpush/> (2026-11-20) | "If your job is disabled or fails, logs generated during that period are permanently lost." Logpush "cannot backfill historical data". |
| C5 | A Datadog job is created new; an existing job is not repointed to Datadog. | **confirmed** | <https://developers.cloudflare.com/logs/logpush/logpush-job/enable-destinations/datadog/> (2026-04-23) | "The Datadog destination is exclusive to new jobs and might not be backward compatible with older jobs. Create new jobs ... If you try to modify an existing job for another destination to push logs to Datadog, you may observe errors." |
| C6 | Datadog's limits apply to a job and cannot be changed from it; when they bite, logs are late, not lost. | **confirmed** | same page | 5 MB a payload, 1 MB a log, 1,000 entries an array. "It is not possible to override these limitations." "Logpush will not drop unsent logs". |
| C7 | The Datadog page lists only the US intake host. | **confirmed** | same page; <https://docs.datadoghq.com/api/latest/logs/> | Both endpoints shown are on `http-intake.logs.datadoghq.com`. Datadog's own reference lists an intake host for each of its sites. |
| C8 | A timestamp format should be chosen, not left to the default. | **confirmed** | <https://developers.cloudflare.com/logs/logpush/logpush-job/log-output-options/> (2026-06-17) | "The dashboard defaults to `rfc3339` and the API defaults to `unixnano`." An update replaces `output_options` whole: anything left out goes back to its default. The validator here requires the format to be stated, and an update always sends the whole object. |
| C9 | A job's name and dataset are settled when it is created. | dataset: **confirmed**; name: the pages disagree | <https://developers.cloudflare.com/logs/logpush/examples/example-logpush-curl/>, <https://developers.cloudflare.com/logs/logpush/logpush-job/api-configuration/> (2026-12-17) | The first page says of the dataset "this parameter cannot be changed after the job is created" and of the name "the name cannot be changed after the job is created"; the second says "You can update the name later if needed." Here the name is the identity, so the scripts never send a new one, and a changed dataset is refused. |
| C10 | A job's configuration holds the destination's key, and whoever can read jobs can read it. | **confirmed** | <https://developers.cloudflare.com/logs/logpush/permissions/> (2026-04-27) | "... all Logpush API operations require **Logs: Write** permission because Logpush jobs contain sensitive information." The token these scripts are given can therefore read every job's key. They never print or compare one. |
| C11 | The fields of Workers trace events. | **confirmed** | <https://developers.cloudflare.com/logs/logpush/logpush-job/datasets/account/workers_trace_events/> (2026-09-14) | Thirteen fields. `Event`: "Details about the source event." `Exceptions`: "List of uncaught exceptions during the invocation." `Logs`: "List of console messages emitted during the invocation." The `logs` and `exceptions` fields share a limit of 16,384 characters before they are cut. |
| C12 | Does changing an existing job's destination, its key included, need an ownership challenge or anything else? | **not confirmed in the documentation as of 2026-12-22** for HTTP and Datadog destinations | <https://developers.cloudflare.com/logs/logpush/examples/example-logpush-curl/> (2026-10-22), <https://developers.cloudflare.com/logs/logpush/logpush-job/logpush-ownership-challenge/> (2026-10-22), <https://developers.cloudflare.com/logs/logpush/logpush-job/api-configuration/> (2026-12-17) | The first page says "To modify **destination_conf**, you will need to request an ownership challenge and provide the associated token with your update request." The second lists HTTP endpoints and Datadog as needing no ownership challenge, but speaks of creating a job, not of updating one. No page says whether an update validates the destination again. The third says that after a change logs "may continue to be sent to the old destination for approximately 10-15 minutes". The scripts send a changed destination alone, with no challenge, from `apply` and from `rekey`; if Cloudflare refuses, the refusal is reported and nothing is changed. |

## Lessons: Datadog, from one trial

These come from one 14-day trial of Datadog as a second log destination beside Axiom, fed by
one Cloudflare Logpush job. Each point keeps its own mark: **observed**, **read**,
**inferred** or **not done**, with its date. Sections 4 and 5 were not done: nothing in this
README, and nothing in the Datadog backend, presents Datadog monitor or dashboard behaviour
as observed. Where a point rests on a vendor page, that page was read again on 2026-12-22 and
the result follows the point in *italics*. Datadog's pages carry no date of their own.

### 1. Logpush to Datadog

- **L1.1** (observed, 2026-12-12) The job was made by hand in Cloudflare's dashboard, not by
  API, so it sat outside the repository's job file and outside its validator. The price of
  that: its fields and filter were checked by a second reader from a screenshot before it was
  enabled. A plan/apply script should be able to list a job it does not manage and say it
  will not touch it. *This repository's `plan` does exactly that.*
- **L1.2** (observed, 2026-12-12) The Datadog destination form asks for six things: the
  intake endpoint (host and path, no scheme), the API key, a service name, a host name, a
  source value and tags. The US site and the v2 logs intake were used. *Confirmed: the page
  names the endpoint, the key, and "Service, Hostname, Datadog ddsource field, and ddtags".*
- **L1.3** (read: Cloudflare, "Enable Datadog" Logpush destination page, last updated
  2026-04-23, read 2026-12-12) That page lists only the US intake host; other sites are not
  shown there. Datadog's limits of 5 MB a batch, 1 MB a log and 1,000 logs a batch apply and
  cannot be changed from the job; when they bite, logs are late, not lost. A Datadog job is
  created new; an existing job cannot be repointed to it. *Confirmed on all four counts; the
  page is still dated 2026-04-23. See C5 to C7.*
- **L1.4** (observed, 2026-12-12) Dataset: Workers trace events. Seven fields and no others:
  entry point, event timestamp in milliseconds, event type, logs, outcome, script name,
  script version. The request's own event field and the exceptions field were left out on
  purpose, because they can carry visitors' details. *The field names are confirmed (C11).
  That those two fields can carry visitors' details is the trial's judgment; the page
  describes them only as the source event's details and the uncaught exceptions.*
- **L1.5** (observed, 2026-12-12) Filter: a narrow filter, one Worker and one event type, no
  sampling, narrower than the first vendor's job, so the trial received a low, steady volume
  by design.
- **L1.6** (observed, 2026-12-12) Timestamp format: RFC 3339 was chosen in the job's advanced
  options, to match the other jobs. *Confirmed as a choice worth making (C8).*
- **L1.7** (observed, 2026-12-12) Destination validation: Cloudflare sent two records reading
  "content: test" to the destination at setup. They arrive as ordinary logs, tagged like the
  real ones, and stay in the index. *The test upload is documented for HTTP destinations
  (C2). The Datadog page does not mention it, and no page gives the count of two: not
  confirmed in the documentation as of 2026-12-22.*
- **L1.8** (observed, 2026-12-12) The account's plan allows a fixed number of jobs per
  dataset. Know the limit before promising a second vendor; if a slot must be freed, record
  the job's settings first so it can be restored. *Changed: the documented limit is now
  "generally 1,000", with four kept by some existing Enterprise accounts (C3). The advice
  stands: know your account's number.*
- **L1.9** (observed, 2026-12-18) Turning it off: the job was paused (disabled), not deleted.
  While paused nothing is sent. This is not the same as taken down: the job, the destination
  with its key, and the key itself all still exist. A full take-down is: delete the job,
  restore anything that gave up its slot and prove it with one deliberate failing request,
  revoke the vendor key, delete the stored credential, and ask the vendor to delete the trial
  organisation's data. *Confirmed, and what is not sent while paused is never sent (C4).*

### 2. Ingestion

- **L2.1** (observed, 2026-12-12) Timestamps: without help, every record carried its arrival
  time. Records arrive in small batches one to three minutes late, so two runs could share an
  instant and the delivery delay was hidden. A date remapper on the record's own millisecond
  timestamp fixed it. It is the first processor to add. *Confirmed:
  <https://docs.datadoghq.com/logs/log_configuration/processors/log_date_remapper/> lists six
  default date attributes (`timestamp`, `date`, `_timestamp`, `Timestamp`, `eventTime`,
  `published_date`) and says that without one of them "Datadog timestamps the logs with the
  date it received them". Cloudflare's timestamp field is not among the six. The delay of one
  to three minutes is the trial's figure; Cloudflare says only that Logpush "processes data
  approximately once per minute".*
- **L2.2** (observed, 2026-12-12) Service, source, host and an environment tag were set at
  the destination and arrived as set. Source picks the vendor's integration pipeline; the
  Cloudflare one is built for the HTTP requests dataset and did nothing to Workers trace
  events. It is read-only and can be left. *Confirmed that the source selects the pipeline:
  <https://docs.datadoghq.com/logs/log_configuration/pipelines/> says the integration
  pipeline is installed "after Datadog receives the first log with this source". What that
  pipeline does to trace events is not documented.*
- **L2.3** (observed, 2026-12-12) Shape: a Workers trace event's logs field is a list, one
  item for each line the run wrote. Each item has a level, a timestamp and a message, and the
  message is itself a one-item list holding the line as JSON text. Datadog parses the outer
  record and leaves that text unopened, so nothing inside a line is a field on arrival.
  *Cloudflare's sample on the Workers Logpush page shows the same shape: `Logs` as a list of
  `Level`, `Message` (a list) and `TimestampMs`.*
- **L2.4** (observed, 2026-12-12) A pipeline was needed, and three things failed on a live
  record before one worked: a grok parser cannot follow a path through a list (its sample
  stays green anyway, because the sample tests the rule and not where the text is); an array
  processor can lift one item out but matches only on a real field of the item and takes the
  first match; a grok parser cannot read that lifted value because it is still a list. What
  worked: a string builder that writes every line out as one text attribute, then a grok
  parser over that attribute which skips to each label and takes the number after it.
  *Partly confirmed.
  <https://docs.datadoghq.com/logs/log_configuration/processors/array_processor/>: "The first
  matching element is selected."
  <https://docs.datadoghq.com/logs/log_configuration/processors/string_builder_processor/>:
  the processor accepts "attributes with values or an array of values".
  <https://docs.datadoghq.com/logs/log_configuration/processors/grok_parser/> now gives a
  sample three results, one of them "Match with a warning: A rule matches the sample but
  extracts no fields". That a grok parser cannot follow a path through a list is not
  confirmed in the documentation as of 2026-12-22.*
- **L2.5** (observed, 2026-12-12; no documented figure found) The string builder cut its
  output at about a thousand characters. The longest line arrived incomplete, and on a run
  with extra lines the wanted numbers fell past the cut. Write a grok rule that does not need
  the text to be complete, and put the fields you need early in the line. *Changed: the
  figure is now documented. The string builder page says "Results of a template cannot exceed
  1024 characters."*
- **L2.6** (observed, 2026-12-12) Extracted numbers must be made measures before they can be
  compared or charted. A pipeline acts only on records that arrive after it; it never
  rewrites old ones. *Measures: confirmed as the way to aggregate and range-filter
  (<https://docs.datadoghq.com/logs/explorer/facets/>). That a pipeline never rewrites old
  records is not confirmed in so many words as of 2026-12-22; the pipelines page says it only
  of automatic processing: "Logs that are already processed don't change."*
- **L2.7** (observed, 2026-12-12) Attribute names are case-sensitive, and a wrong capital
  returns nothing with no warning. The sender's own capitals are the reference. *Confirmed:
  <https://docs.datadoghq.com/logs/explorer/search_syntax/>: "Attributes searches are case
  sensitive."*
- **L2.8** (not done) The per-line level was not mapped to Datadog's status, and no size or
  rate limit was met at this volume.
- **L2.9** (inferred, 2026-12-12) Datadog reshapes once at arrival and then every search and
  monitor has the fields; Axiom reshapes at query time in every query. Awkward shapes such as
  a list of lines are better flattened before they are sent.

### 3. Keys

- **L3.1** (read: Datadog's API and application keys documentation, read 2026-12-12; page
  date not recorded) An API key can only send data in, for the whole organisation; it does
  not expire and cannot be scoped. An application key, or the newer personal and service
  access tokens, read and change, and carry scopes. *Read again on 2026-12-22 at
  <https://docs.datadoghq.com/account_management/api-app-keys/>. Confirmed: API keys "are
  unique to your organization"; "API keys and application keys are long-lived and have no
  built-in expiration"; scopes are described for application keys; access tokens "do not need
  an API key, require scopes, and can expire". That an API key cannot be scoped is not stated
  in those words: the page describes scopes for application keys and tokens and none for API
  keys.*
- **L3.2** (observed, 2026-12-12) For Logpush only an API key is needed. Because it cannot be
  scoped, the controls left are one key for each sender, named for it, and revoking that one
  alone. *The same page recommends several API keys, one for each way of sending, and says a
  revoked key can be restored for seven days.*
- **L3.3** (observed, 2026-12-12) The vendor's Cloudflare integration also offers to pull
  metrics with a Cloudflare credential of yours, and its form accepts a global key. That is
  the opposite direction of trust: logs are pushed and the vendor holds nothing of yours;
  metrics are pulled and the vendor holds a key, so its reach is the whole question. If used
  at all: a token of two read permissions on one named zone, with an end date, never an
  account-level permission. *Changed in part. Cloudflare's page for the integration
  (<https://developers.cloudflare.com/analytics/analytics-integrations/datadog/>) still says
  to enter the global API key. Datadog's page (<https://docs.datadoghq.com/integrations/cloudflare/>)
  now asks for an API token, calls API keys legacy, and lists eight read permissions, four of
  them at account level. So the page asks for more than the trial advises; weigh that before
  using it.*
- **L3.4** (observed, 2026-12-12) Keeping it out of files and output: the key went from the
  credential manager into the destination form and nowhere else; screenshots for review
  showed names only, with the browser's address bar cropped because it carries the account
  identifier.
- **L3.5** (inferred) A destination definition holds the key. A plan/apply comparison should
  treat the destination as write-only: never print it, and compare on everything else. *This
  repository does that for the key itself (see [Logpush](#logpush)); C10 is why it matters.*

### 4. Monitors

- **L4.1** (not done) No Datadog monitor was built in the trial; they were planned and the
  trial was paused first. Nothing here is observed for Datadog's query shapes, no-data
  alerting or evaluation delay.
- **L4.2** (observed on a separate heartbeat service, December 2026) "A source has gone
  quiet" was caught best by a heartbeat the source itself sends to a separate service, with a
  short grace period, not by a "no logs" monitor on the same pipe that may be what broke.
  Every deploy that restarts the source trips it for a minute; expect a down and a recovery,
  and say so in the runbook.
- **L4.3** (inferred, from L2.1) Any "no data" or threshold monitor on Logpush data needs an
  evaluation delay longer than the delivery delay of one to three minutes, or it will fire on
  lateness. *The validator here requires five minutes on every Datadog monitor. Axiom's
  monitors have a delay setting too
  (<https://axiom.co/docs/monitor-data/configure-monitors>): "If your data arrives late, set
  Delay".*
- **L4.4** (observed, November 2026) The Workers trace-events dataset carries the Worker's
  own console output only; lines written by a container behind a Worker do not reach that
  export. A monitor written on such lines can never fire. Make each monitor fire once on
  purpose before trusting it.
- **L4.5** (observed, 2026-12-20) A monitor on a figure the source writes only at the end of
  a completed run reads stale while the source is busy, which is exactly when it matters.

### 5. Dashboards and notifications

- **L5.1** (not done) No dashboard or notification target was defined by API in the trial.
  Nothing to report on echoed fields. *The fields the Datadog backend ignores are therefore
  taken from Datadog's API reference alone.*

### 6. Trial

- **L6.1** (observed, 2026-12-12) Fourteen days from sign-up. No agent, host map or trace was
  available to this setup, because Workers and containers run no agent; logs and the metrics
  pulled by the integration were.
- **L6.2** (observed) Volume was low and steady by design. No cost or volume surprise.
- **L6.3** (not read) What the trial includes and excludes for logs, and what happens to data
  and configuration when it ends, were not read. Deleting the data is a request to the
  vendor.

### 7. What cost time

- **L7.1** The nested list-of-lines shape and the three processors that could not open it
  (L2.3, L2.4).
- **L7.2** The green sample on a grok rule that was reading nothing (L2.4).
- **L7.3** Case-sensitive attribute names failing silently (L2.7).
- **L7.4** The job limit, found only when the fifth job was wanted (L1.8).
- **L7.5** The dashboard's Logpush menu moving between two places in the navigation
  (observed, 2026-12-12).
- **L7.6** Sorting out which of four kinds of credential does what (L3.1).
- **L7.7** Deciding what must never be exported before opening the vendor's setup guide,
  which suggests the HTTP requests dataset: that is every visitor's request, and it stayed
  off (observed, 2026-12-12). *Datadog's integration page still uses `http_requests` as its
  example dataset.*

**Access tokens.** Datadog's documentation now points new integrations to personal and
service access tokens, sent as `Authorization: Bearer`, in place of an application key. The
scripts here use the API key and application key pair, which the API reference still
documents (<https://docs.datadoghq.com/api/latest/>, read 2026-12-22). Access tokens are the
likely next step for this tool.

## The approach

Everything configured in the monitoring service lives as JSON files in a small
account-configuration repository: for Axiom the dataset, views, email notifier, monitors and
dashboard; for Datadog the log pipelines, monitors and dashboards. One script per service
compares the files with the live account and creates or updates whatever differs. A third
does the same for the Cloudflare Logpush jobs that ship a Worker's lines to either.

Nothing is configured by hand in the service's UI; the UI is for reading. Losing the account
then means running the scripts against a new one, plus a short checklist of clicks (sign-in,
time zone, tokens).

Account configuration gets a repository of its own, not a corner of a service's repository,
because configuration for several services belongs to none of them.

A view tried by hand before it goes into `views.json` is easy to make as the wrong thing. A
view is made under **Views**, **New view**, and the last step there is **Create view**
(confirmed: <https://axiom.co/docs/query-data/views>, read 2026-12-22). The query editor's
**Save** makes a saved query instead (confirmed:
<https://axiom.co/docs/query-data/save-export-query>, read 2026-12-22: "A saved query only
includes the APL query itself, not the query results"), and nothing reads a saved query as a
view (observed in use, 2026-12-22; the documentation does not say). A view's output must
contain `_time` (observed in use, 2026-12-22; the views page does not mention it). Both
example views project it.

## The alerts, few and broad

- **Silence.** The quietest source's line count over the window, under half of what is
  expected of it, with "alert on no data" on. A source that stops entirely and a source that
  slows to a trickle are the same alert.
- **Errors.** Any error-level line, or a failed invocation that carries a line of yours, with
  readable columns projected so the email is not a blob. The line of yours is the point. The
  worked case (observed in use, 2026-12-22): a scheduled handler's invocation can end
  "canceled", with no line, beside a normal one for the same scheduled time, when the
  platform refuses a repeat delivery. A rule that counts failed invocations by outcome alone
  pages on every such repeat. Require a line of yours, as this rule does, or pair outcomes by
  scheduled time.
- **One threshold** on the number your service promises.
- **One email notifier** to a team mailbox.

Records about the same moment can land minutes apart, in separate batches (observed in use,
2026-12-22). A rule that compares two of them therefore judges a moment only after it has
settled: it reads no later than some minutes ago. If one of the pair is still missing then,
the rule alerts. It fails towards alerting, because a pair that never completes is what the
rule is for. The end of time such a rule names is the query of A13, so it begins with a
start.

The fast path depends on neither Cloudflare nor Axiom: a heartbeat the source itself sends
to a separate service, and status checks from outside. A "no lines" alert rides the same pipe
that may be what broke (L4.2).

The silence alert's most common job is not a crashed server. It is a scheduled task that
quietly stopped: the nightly run that was disabled during a migration, the timer that did
not survive a redeploy. Nothing logs an error, because nothing runs. See
[the daily checker](#a-second-example-a-daily-checker).

## Drills

Every alert is drilled before it is trusted, and once a quarter after that. **A monitor that
has never fired in a test is unknown, not green.**

- Silence: stop one source for fifteen minutes (for a daily task, skip one run) and wait for
  the email.
- Errors: write one error-level line on purpose.
- Threshold: push the promised number over its line in a test dataset, or lower the line
  for one evaluation and put it back.
- Write down the date, who ran it, and how long the alert took to arrive.

**A query is proven before the first apply that carries it.** The simulated APIs prove the
scripts, not the queries. Run each query in the vendor's editor twice: with a control that
should return rows, and with one that should return none. Record the date beside the drill's.

**A check binned by the clock has a partial bin at each end**, and a minimum taken over them
reads low (observed in use, 2026-12-22). Drop the partial bins, and list the quietest whole
bins with their times, not one lowest number.

Where this came from: a drill found a silence monitor that could never fire. Its query
returned several columns, and the monitor behaved as though the threshold were judged on one
of them. That account is observed in use and not confirmed: the documentation says any
numeric value in the table is judged (A4). On either reading the repair was the same, one
number. A second monitor was written on lines that never reach the export at all (L4.4). Both
looked green for as long as nobody tested them.

## The files

Everything specific to a project lives in one directory, passed as `--config` (default
`./config`). The scripts and tests are generic. `examples/config/` shows the shape:

| File | What it holds |
| --- | --- |
| `sources.json` | Each source of lines, and how many lines to expect from it per window. |
| `axiom/datasets.json`, `notifiers.json`, `views.json`, `monitors.json` | One list each, one object per named thing. |
| `axiom/dashboard.json` | One dashboard document. |
| `datadog/site.json`, `notify.json` | Which Datadog site; the notification handle. |
| `datadog/pipelines.json`, `monitors.json`, `dashboards.json` | One list each, in the shape Datadog's API takes. |
| `logpush/jobs.json` | The account's jobs-per-dataset limit, and the Logpush jobs. |

**The name is the identity.** A renamed object is a new one, and the old one becomes
"unmanaged": listed by every plan, never deleted.

**The silence query is generated.** A monitor with `"queryFrom": "sources"` has its query
made from `sources.json`: the line count of each source over the window, divided by the
lines expected of it, then the smallest of those. The result is one number (A4), so a
threshold of `0.5` reads "the quietest source sent under half of what was expected", and
several sources cost one monitor (A3).

**What the Axiom validator checks, offline:** the files parse; names are unique; every chart
has a layout entry and the reverse; every monitor names a notifier that exists and has exactly one query, written or generated;
no view, monitor or chart query compares `_time`, or a column binned from it, with `ago()` or
`now()` unless its first `where` gives `_time` a start (A13);
no email address, token prefix or long hex string is
anywhere in the directory; the dashboard passes Axiom's published JSON schema (with the one
field of A10 taken out first).

The time rule refuses and never rewrites a query. It reads the text of a query and does not
run it. A start counts when the first `where` holds `_time >` or `_time >=` something, the
same turned round, or `_time between (...)`, joined to the rest by `and` alone; a start under
an `or` or a `not`, inside a function call, or in a later `where` is refused. A column
counts as binned from `_time` when the query names it from `bin()` or `bin_auto()`; a column
renamed from `_time` any other way is not followed.

**What plan and apply do.** `plan` lists each object as create, update (naming the fields
that differ, never their values) or unchanged, then the unmanaged ones. `apply` works in a
fixed order (Axiom: dataset, notifier, views, monitors, dashboard; Datadog: pipelines,
monitors, dashboards) and prints ids and names only. It never deletes, and an Axiom dataset
is only ever created. The comparison ignores the fields a service sets itself (A6, A7) and
only those; each backend lists them in one place, `ECHOED`.

## Logpush

`logpush/jobs.json` holds the jobs. A destination is written as its kind, host and path, the
parameters and request headers that are not secret, and the *name* of the environment
variable that holds its ingest token:

```json
{
  "jobsPerDataset": 4,
  "jobs": [
    {
      "name": "service-logs-to-axiom",
      "dataset": "workers_trace_events",
      "destination": {
        "kind": "https",
        "host": "api.axiom.co",
        "path": "/v1/datasets/service-logs/ingest",
        "params": { "timestamp-field": "EventTimestampMs" },
        "headers": { "Content-Type": "application/x-ndjson" },
        "tokenEnv": "AXIOM_INGEST_TOKEN"
      },
      "filter": { "where": { "key": "ScriptName", "operator": "eq", "value": "service-a" } },
      "output_options": {
        "field_names": ["EventTimestampMs", "EventType", "Logs", "Outcome", "ScriptName"],
        "timestamp_format": "rfc3339"
      }
    }
  ]
}
```

```sh
scripts/logpush-validate.sh --config examples/config
scripts/logpush-apply.sh plan --config examples/config
scripts/logpush-apply.sh apply --config examples/config
scripts/logpush-apply.sh resume service-logs-to-axiom --config examples/config
scripts/logpush-apply.sh pause service-logs-to-axiom --config examples/config
scripts/logpush-apply.sh rekey service-logs-to-axiom --config examples/config
```

What the scripts hold to, and the lesson each rule comes from:

- **A job the file does not name is listed and never touched** (L1.1). `plan` prints it as
  unmanaged and says so; `pause`, `resume` and `rekey` refuse it.
- **The destination's key is write-only** (L3.5, C10). It is put into the destination when a
  job is created, when its destination changes, or when you run `rekey`, and at no other
  time. It is never compared and never printed. Cloudflare's listing returns every job's
  key; in every mode the scripts take those keys for one purpose, to scrub them from
  everything printed after the listing, because a key on a live job may be in no variable. Everything else about the destination is
  compared: kind, host, path, every other parameter and header. A plan names the part that
  differs and never its value.
- **A changed destination is sent alone, with no ownership challenge** (C12). That holds for
  an `apply` that finds a destination changed and for `rekey`. That Cloudflare accepts this
  for HTTP and Datadog destinations is not confirmed in the documentation as of 2026-12-22.
  If it refuses, the refusal is printed, scrubbed, and the job is as it was. Such an update
  may also upload one validation test record (C2).
- **A new job is created paused.** Read it on the next plan, then `resume` it. Nothing is
  exported by an apply alone.
- **"Turned off" means paused** (L1.9, C4). `pause` and `resume` change one flag on one
  managed job; plan and apply never change it, and a plan names the managed jobs that are
  paused. What is not sent while a job is paused is never sent.
- **A Datadog job is created new, never repointed** (L1.3, C5). If a job of that name exists
  and points elsewhere, the scripts refuse and ask for a new name. A job's dataset is never
  changed either (C9).
- **The jobs-per-dataset limit is checked before a job is added** (L1.8, C3). `jobsPerDataset`
  is your account's number. Over it, plan and apply both refuse before anything is written,
  and remind you to record a job's settings before freeing its slot.
- **Fields that can carry visitors' details are left out by default** (L1.4, L7.7). The
  validator refuses `Event` and `Exceptions` on Workers trace events, and the HTTP requests
  dataset as a whole, unless the job itself says `"visitorDetails": "accepted"`. Other
  datasets are yours to judge; the rule covers what the lessons name.
- **Destination validation leaves test records in the index** (L1.7, C2). Expect them each
  time a job is created, and do not write a monitor they would trip.
- **The timestamp format is stated, and an update sends `output_options` whole** (C8).

**Rotating a key** is four steps, in this order:

1. Make the new key at the vendor and put it in the job's environment variable, the one
   `tokenEnv` names. The old key stays valid for now.
2. Run `scripts/logpush-apply.sh rekey JOB --config DIR`. It sends that one job's destination
   again with the key now in the variable, and no other field: not the name, dataset, fields,
   filter, output options or whether the job sends. It prints `rekeyed job JOB` and nothing
   else. Cloudflare may upload one validation test record to the destination (C2, C12).
3. Wait 15 minutes. After a change Cloudflare may keep sending to the old destination, with
   the old key, for 10 to 15 minutes (C12); a key revoked sooner loses those logs.
4. Revoke the old key at the vendor.

`rekey` refuses, before anything is sent, a job the file does not name, more than one name,
and an empty variable. It also refuses a job whose live destination differs from the file in
anything but the key: run `plan` and `apply` for that first. Sending a
destination this way, with no ownership challenge, is not confirmed in the documentation as
of 2026-12-22 (C12).

**Taking a destination down** is more than pausing, and the scripts do not do it for you,
because they never delete:

1. Delete the job, in Cloudflare's dashboard.
2. Restore anything that gave up its slot for it, and prove the restored job works with one
   deliberate failing request that you then see arrive.
3. Revoke the vendor's key.
4. Delete the stored credential, wherever the key was kept.
5. Ask the vendor to delete the data, and for a trial the trial organisation.

**Limits of the Logpush scripts.** They read and write account-scoped jobs only; a zone's
jobs are not seen, and so not counted against the limit. Because the key is never compared,
a rotated key alone is not a difference to plan or apply: `rekey` is what sends one. If the
listing itself fails, the scripts have not yet learned the keys live jobs hold, so an error
from that one request is scrubbed only of the secrets in the environment. Only the `https` and `datadog` destination kinds are written. The example
uses the Axiom endpoint that A12 calls legacy. None of it has been run against a live
account.

## Datadog

The Datadog files sit beside the Axiom ones and use the same `sources.json`.

**Identity.** A Datadog name is not unique, so every object the scripts create carries a
mark, `managed-by:monitoring-as-code`, and identity is the name among the objects that carry
it. Pipelines and monitors carry it as a tag. A dashboard's tags are kept by Datadog for team
names, so a dashboard carries it as the last line of its description. An object without the
mark is never changed, whatever its name; it is listed as unmanaged.

**Silence.** A monitor with `"queryFrom": "sources"` becomes one log monitor per declared
source, named `<name>: <source>`: one alert decision per source, not one overall. The reason
is on Datadog's log monitor page (<https://docs.datadoghq.com/monitors/types/log/>, read
2026-12-22): a single monitor split by source with a "below" condition triggers for a source
only while that source still sends some lines, or when every source sends none, so one
source stopping alone would pass unseen. This is read, not observed (L4.1).

**Notification.** A monitor's message holds `{{NOTIFY}}`; apply replaces it with the handle
from `notify.json`, with the address typed at the keyboard in it. A dashboard can show a
managed monitor by name: `{{MONITOR_ID:<monitor name>}}` becomes that monitor's id.

**Rules the validator adds for Datadog.** Every pipeline starts with an enabled date
remapper on the record's own timestamp (L2.1), and every monitor has an evaluation delay of
at least five minutes (L4.3).

## A second example: a daily checker

`examples/daily-checker/` is a job that runs once a day and reports one line for each item
it checks; picture a checker that looks at three domains every morning and writes
`{"source": "domain-checker", "item": "...", "result": "ok"}` for each. It has files for
both Axiom and Datadog.

- `sources.json` declares it as one source, with one batch of three lines expected in a
  window of 25 hours: a day, plus an hour for a run that starts late.
- **A missed day** is the generated silence monitor: under half of the items reported in the
  window, or none. This is the alert that catches the scheduled task that quietly stopped.
- **A failed item** is a second monitor: any line whose result is not `ok`. In Axiom it is a
  match monitor, with the result guarded by `isnotempty()` (A5).
- **The dashboard** shows the latest result for each item.

Drill it by skipping one run. The window is long, so the drill takes a day; that is the
price of a daily task, and still cheaper than finding out in a month.

Two cautions. A 25-hour window is far longer than the ten minutes of the first example; the
documentation read for this README gives no upper bound for a threshold monitor's range, so
that is not confirmed as of 2026-12-22. And the Datadog files of this example are written
from the API reference only (L4.1, L5.1).

## Running it

```sh
scripts/axiom-validate.sh --config examples/config
scripts/axiom-apply.sh plan --config examples/config
scripts/axiom-apply.sh apply --config examples/config

scripts/datadog-validate.sh --config examples/config
scripts/datadog-apply.sh plan --config examples/config
scripts/datadog-apply.sh apply --config examples/config

scripts/logpush-validate.sh --config examples/config
scripts/logpush-apply.sh plan --config examples/config
scripts/logpush-apply.sh apply --config examples/config
```

Every `apply` script runs its validator first and stops on a finding, before it asks for
anything.

**Before any apply, read the plan against the lines you expect** from the change in hand. An
unexpected line means an earlier change was committed and never applied. Its queries are
proven (see [Drills](#drills)) before this apply carries them.

**A new view needs a token that may query it.** Under each view a plan would create, the
Axiom plan prints a `note` line: the token needs query access to that view before anything
that reads it can be updated, and a token's access is set when the token is made (A9). An
apply prints no such line.

**An apply is not atomic.** It makes its calls one at a time, in the fixed order. A refused
call stops it and leaves the earlier calls applied; the next plan shows what remains.

| Path | What it is |
| --- | --- |
| `scripts/*-validate.sh` | Check the files offline. Open no connection, need no secret. |
| `scripts/*-apply.sh` | `plan` shows what would change; `apply` makes the changes. |
| `scripts/lib/engine.py` | The plan/apply engine. It knows nothing about any one service. |
| `scripts/lib/backend_axiom.py`, `backend_datadog.py`, `backend_logpush.py` | Everything specific to one service: paths, fields, the files' rules. |
| `scripts/lib/transport.py` | The HTTP client. It sends GET, POST and PUT; it cannot delete. |
| `scripts/lib/checks.py`, `schema.py` | The validator's generic rules, and a JSON Schema checker. |
| `scripts/lib/axiom-dashboard.schema.json` | Axiom's published dashboard schema (see [Licence](#licence)). |
| `examples/config/`, `examples/daily-checker/` | Two example config directories, neutral throughout. |
| `tests/` | The tests, run against simulated APIs on this machine. |

## Secrets

No secret is ever in a file. The validators fail any file that holds an email address, a
token prefix or a long hex string.

| Script | Typed at the keyboard, not shown | From the environment |
| --- | --- | --- |
| `axiom-apply.sh` | the management token, the alert address | |
| `datadog-apply.sh` | the API key, the application key, the alert address | |
| `logpush-apply.sh` | the Cloudflare API token | `CLOUDFLARE_ACCOUNT_ID`; each job's ingest token, in the variable the job names |

Each secret is handed only to the one command that needs it. If one is empty the script
refuses and sends nothing. Everything a script prints is scrubbed of every secret it was
given, the account id included. In the files, the alert address is written
`{{ALERT_ADDRESS}}`.

A Logpush ingest token is read only by an `apply`. Give it to that one command and no
other, from your credential manager, without putting it in your shell's history.

**Rotating the management token** is six steps, in this order:

1. Make the new token at the vendor. Its access is set now and cannot be changed later (A9).
2. Store it in your credential manager.
3. Prove it by use: run a `plan` with it.
4. Prove its limits: make one request it must be refused, and see the refusal.
5. Revoke the old token.
6. Prove the old token is refused: make one request with it, and see the refusal.

The old token is revoked only after the new one has been proven both ways, and the rotation
is finished only when the old one has been seen to fail.

## Tests

```sh
python3 -m unittest discover -s tests -v
```

The tests start simulated Axiom, Datadog and Cloudflare APIs on this machine (small
standard-library HTTP servers that record what they are sent) and run the scripts against
them. They need no account, no secret and no network. They check call order, id
substitution, idempotence (a second plan is all unchanged), refusal without a secret, that
no secret is in any output line, and that nothing is ever deleted.

A test that cannot fail proves nothing, so the safeguards have negative controls in the same
run: each switches one safeguard off and requires the matching check to fail.

## Releases

A release is a signed tag, with notes taken from `CHANGELOG.md`. Releases are immutable: a
tag is never moved, and a release is never edited or replaced. A wrong release takes the
next version.

## Licence

CC0 1.0; see `LICENSE`. **One file is not CC0:** `scripts/lib/axiom-dashboard.schema.json`
is Axiom's published dashboard schema, kept unchanged so the validator can work offline. It
is under the MIT licence of Axiom's documentation repository; see
[THIRD-PARTY.md](THIRD-PARTY.md).
