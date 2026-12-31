"""What the Linear connector's tools are called and what their input means (ASK-6861).

WHY THIS FILE. Two hooks judge a write through the connector: exec_ticket_gate.py
(is this a ticket?) and client-name-pretool.py (does it name a client?). Each one
matched the old tool names. Between 2026-12-21 and 2026-12-22 the connector renamed every
tool (`save_issue` became `CreateIssue`, `UpdateIssue`, `BulkUpdateIssue` and
`RestoreIssue`) and changed the shape of the input. Both hooks then let every call
through and printed nothing. Four tickets were made that way in two days, and the
gate would have refused all four. So the names and the shapes live here, once.

THE NEXT RENAME. A tool of a Linear server whose name does not start with a reading
word, and that is not in WRITES, is `unknown`: exec_ticket_gate.py refuses it and
prints its name. A reading tool is always free, known or not.

LIMIT. A server named only by an id says nothing about being Linear. There a tool
counts as Linear's when it is in WRITES, or is a write in Linear's own spelling
(CreateIssue), or names an issue. An id-named server that renames to another spelling
AND drops the word "issue" is not seen here; on a server with "linear" in its name
every spelling is.
"""
from __future__ import annotations

import base64
import re

UUID = re.compile(r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$", re.I)
# ListIssues, list_issues, getThing: the word ends at a capital or an underscore, so
# "Listen..." or "getaway" is no reading tool.
_READ = re.compile(
    r"^(?:(?:Aggregate|Check|Describe|Extract|Get|List|Query|Read|Retrieve|Search|Suggest|View)(?=[A-Z_]|$)"
    r"|(?:aggregate|check|describe|extract|get|list|query|read|retrieve|search|suggest|view|whoami)(?=[A-Z_]|$))")
# create_issue, close_issues. Not create_kms_issuer or issue_cert: another connector's
# tools, refused by mistake when this read "issue" anywhere (PR #1579 round 1).
_AN_ISSUE = re.compile(r"_issues?(?:_|$)")
_PASCAL = re.compile(r"^[A-Z][a-z]+(?:[A-Z][a-z]*)+$")

# The tools that make, change or reopen a ticket, and the shape each one speaks.
TICKET_TOOLS = {
    "save_issue": "legacy",
    "CreateIssue": "create",
    "UpdateIssue": "update",
    "BulkUpdateIssue": "bulk",
    "RestoreIssue": "restore",
    "CreateProject": "project-create",
    "UpdateProject": "project-edit",
    "save_project": "project-legacy",
    "CreateAutomation": "automation-create",
    "EditAutomation": "automation-edit",
}

# Every other write the connector offers. fixtures/linear_connector/offered.json is the
# list a real session was offered; test_linear_connector.py compares the two.
_OTHER_WRITES = """
AddTeamMember BulkAddTeamMember CreateAttachmentFromUpload CreateDocument CreateDocumentTemplate
CreateFile CreateInitiative CreateInitiativeLabel CreateInitiativeUpdate CreateInitiativeView
CreateIssueLabel CreateIssueTemplate CreateIssueView CreateProjectLabel
CreateProjectMilestone CreateProjectSlackChannel CreateProjectTemplate CreateProjectUpdate
CreateProjectView CreateRelease CreateReleaseNote CreateTeam CreateTeamResource CreateUserSkill
CreateWorkspaceResource DeleteAttachment DeleteAutomation DeleteComment DeleteDocument
DeleteDocumentTemplate DeleteInitiative DeleteInitiativeLabel DeleteInitiativeUpdate
DeleteInitiativeUpdateDraft DeleteInitiativeView DeleteIssue DeleteIssueLabel DeleteIssueView
DeleteProject DeleteProjectLabel DeleteProjectMilestone DeleteProjectUpdate
DeleteProjectUpdateDraft DeleteProjectView DeletePullRequestComment DeleteReviewCriterion
DeleteTeamResource DeleteUserSkill DeleteWorkspaceResource EditComment EditPullRequestComment
EnablePullRequestAutoMerge GenerateReleaseNoteContent MergeInitiativeLabels MergeIssueLabels
MergeProjectLabels MergePullRequest PinDocument PostComment PrepareFileUpload PromptCodingSession
RemoveTeamMember ReportMissingFeature RerunPullRequestReview ResolveComment RestoreDocument RestoreInitiative
RestoreInitiativeLabel RestoreIssueLabel RestoreProject RestoreProjectLabel RetireInitiativeLabel
RetireIssueLabel RetireProjectLabel RetryPullRequestCheck RunAutomation SaveReviewCriterion
SetReminder ShareDocument StopCodingSession SubmitPullRequestReview SubmitToolFeedback
UpdateAttachment UpdateAutomation UpdateCycle UpdateDocument UpdateDocumentTemplate
UpdateInboxNotification UpdateInitiative UpdateInitiativeLabel UpdateInitiativeUpdate
UpdateInitiativeView UpdateIssueLabel UpdateIssueTemplate UpdateIssueView
UpdateProjectLabel UpdateProjectMilestone UpdateProjectTemplate UpdateProjectUpdate
UpdateProjectView UpdatePullRequest UpdatePullRequestReviewFinding UpdateRelease UpdateReleaseNote
UpdateRiskAssessment UpdateTeam UpdateTeamMemberRole UpdateTeamResource UpdateUserSkill
UpdateWorkspaceResource UpsertInitiativeUpdateDraft UpsertProjectUpdateDraft
""".split()

# The names before 2026-12-22, for a client still holding the old list.
_OLD_WRITES = """
create_attachment create_attachment_from_upload create_initiative_label create_issue_label
delete_attachment delete_comment delete_diff_comment delete_home_resource delete_review_criterion
delete_status_update mark_notification merge_diff prepare_attachment_upload prepare_file_upload
request_linear_review resolve_diff_thread restore_initiative_label restore_issue_label
restore_project_label retire_initiative_label retire_issue_label retire_project_label save_comment
save_diff_comment save_document save_home_pin save_home_section save_initiative
save_initiative_label save_issue_label save_milestone save_project_label save_release
save_release_note save_review_criterion save_status_update share_document share_issue
submit_diff_review unshare_document unshare_issue update_diff update_diff_finding
""".split()

WRITES = frozenset(TICKET_TOOLS) | frozenset(_OTHER_WRITES) | frozenset(_OLD_WRITES)


def linear_tool(tool_name):
    """The bare tool name when `tool_name` is a Linear connector's, else ''."""
    parts = str(tool_name or "").split("__")
    if len(parts) < 3 or parts[0] != "mcp":
        return ""
    server, tool = "__".join(parts[1:-1]), parts[-1]
    if "linear" in server.lower():
        return tool
    if UUID.match(server) and (
            tool in WRITES or _PASCAL.match(tool) or _AN_ISSUE.search(tool)):
        return tool
    return ""


def is_read(tool):
    return bool(_READ.match(tool or ""))


def kind(tool_name):
    """'' not Linear's | read | write | unknown | a TICKET_TOOLS shape."""
    tool = linear_tool(tool_name)
    if not tool:
        return ""
    if tool in TICKET_TOOLS:
        return TICKET_TOOLS[tool]
    if tool in WRITES:
        return "write"
    return "read" if is_read(tool) else "unknown"


def unknown_writes(offered):
    """The offered tools that write and that no check knows."""
    return sorted(t for t in offered if t not in WRITES and not is_read(t))


# ---------------------------------------------------------------- the input shapes

def ref(value):
    """A state or project as one string: 'Done', or {id}, {name} or {type}."""
    if isinstance(value, dict):
        value = value.get("id") or value.get("name") or value.get("type")
    return str(value or "").strip()


def issue_ids(shape, tin):
    if shape == "legacy":
        return [str(tin["id"])] if tin.get("id") else []
    rows = tin.get("issues") if shape == "bulk" else [tin.get("issue")]
    return [ref(r) for r in rows or [] if ref(r)]


def _patched(text, value):
    """(`text` after a v4a patch, whether each line it names was found). A hunk is placed by all its
    old lines, because a finish list is read by its section (ASK-8277). Lines are compared by their
    words, because Linear hands out `*` and `[a](<b>)` for `-` and `[a](b)`."""
    def words(ln):
        return re.findall(r"\w+", ln)
    lines, start, groups = text.splitlines(), None, []
    for hunk in re.split(r"(?m)^@@", value if value.startswith("@@") else "@@\n" + value)[1:]:
        anchor, *rows = hunk.splitlines() or [""]
        groups += [[" " + anchor.strip(" @")], rows]
    for rows in groups:
        rows = [ln for ln in rows if ln[:1] == "+" or ln[1:].strip() and not ln.startswith("***")]
        old = [words(ln[1:]) for ln in rows if ln[:1] != "+"]
        full = [i for i in range(start or 0, len(lines)) if lines[i].strip()]
        spot = next((full[k:] for k in range(len(full) + 1) if [words(lines[i]) for i in full[k:k + len(old)]] == old), None)
        if spot is None:
            return "\n".join([text] + [ln[1:] for ln in value.splitlines() if ln[:1] == "+"]), False
        first = done = spot[0] if old else len(lines) if start is None else start
        new = []
        for ln in rows:
            new += [ln[1:]] if ln[:1] == "+" else lines[done:spot[0] + (ln[:1] != "-")]
            done = done if ln[:1] == "+" else spot.pop(0) + 1
        lines[first:done] = new
        start = first + len(new) if rows else start
    return "\n".join(lines), True


def can_place(current, change):
    """False when a patch names a line the text does not have, so where it lands is a guess."""
    text, found = current or "", True
    for op in change if isinstance(change, list) else []:
        if (op or {}).get("type") == "patch":
            found = found and _patched(text, str(op.get("value") or ""))[1]
        text = edited(text, [op])
    return found


def edited(current, change):
    """The text after an edit: a string replaces it; [{type, value}] applies in order.
    """
    if change is None:
        return current or ""
    if isinstance(change, str):
        return change
    text = current or ""
    for op in change if isinstance(change, list) else []:
        value = str((op or {}).get("value") or "")
        how = (op or {}).get("type")
        if how in ("replace", "set"):
            text = value
        elif how == "prepend":
            text = value + text
        elif how == "append":
            text += value
        elif how == "patch":
            text = _patched(text, value)[0]
    return text


def automation_can_file(shape, tin):
    """True when the automation may change more than the item that started it.

    It then can create tickets inside Linear, where no hook of ours runs. The connector
    does not say what an omitted grant means, so a new automation has to say false.
    """
    grant = (tin.get("capabilities") or {}).get("allowChangesOutsideTrigger")
    return grant is not False if shape == "automation-create" else grant is True


# Names and ids the workspace already holds. Everything else a caller typed is prose.
_NOT_PROSE = frozenset(("id", "ids", "labels", "state", "team", "project", "type"))


def prose(tool, tin):
    """Every string an agent typed into a Linear write, for the client-name check.

    A label tool is left out: a label is a name, and its call has no body that could
    carry the skip line.
    """
    if "label" in tool.lower() or is_read(tool):
        return ""
    out = []

    def walk(v):
        if isinstance(v, str):
            out.append(v)
        elif isinstance(v, list):
            for x in v:
                walk(x)
        elif isinstance(v, dict):
            for k, x in v.items():
                if k not in _NOT_PROSE:
                    walk(x)

    walk(tin)
    if tin.get("encoding") == "base64":
        try:
            out.append(base64.b64decode(str(tin.get("content") or "")).decode("utf-8", "replace"))
        except ValueError:
            pass
    return "\n".join(out)
