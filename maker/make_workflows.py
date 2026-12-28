"""Writes the three demo workflow files for the book club chain.

The files follow the layout of Alteryx workflow files (element names, tool names, setting names).
All content is invented. No Alteryx Designer was available, so "opens in Designer" is not tested.

Run from the lab folder:  uv run python maker/make_workflows.py
Writes to demo/workflows/.
"""
from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

OUT = Path(__file__).resolve().parent.parent / "demo" / "workflows"
CONNECTION = "BOOKCLUB_DB"
SHARE = r"\\bookclub-fs\marketing"
BASE = "AlteryxBasePluginsEngine.dll"
LOCKIN = "LockInEngine.dll"


def annotation(text: str = "") -> str:
    default = f"<DefaultAnnotationText>{escape(text)}</DefaultAnnotationText>" if text else "<DefaultAnnotationText />"
    return ('<Annotation DisplayMode="0"><Name />' + default + '<Left value="False" /></Annotation>')


def node(tool_id: int, plugin: str, x: int, y: int, config: str, note: str = "",
         dll: str | None = None, entry: str | None = None, extra: str = "", size: str = "") -> str:
    engine = f'<EngineSettings EngineDll="{dll}" EngineDllEntryPoint="{entry}" />' if dll else ""
    return (f'<Node ToolID="{tool_id}"><GuiSettings Plugin="{plugin}"><Position x="{x}" y="{y}"{size} /></GuiSettings>'
            f'<Properties><Configuration>{config}</Configuration>{annotation(note)}{extra}</Properties>{engine}</Node>')


def text_box(tool_id: int, x: int, y: int, text: str) -> str:
    cfg = (f'<Text>{escape(text)}</Text><Font name="Arial" size="8.25" style="0" /><TextColor name="Black" />'
           '<FillColor name="White" /><Shape shape="0" /><Justification Justification="4" />')
    return node(tool_id, "AlteryxGuiToolkit.TextBox.TextBox", x, y, cfg, size=' width="420" height="96"')


# ---- in-database tools ----
def db_input(tool_id, x, y, query, note):
    cfg = f"<Connection>{CONNECTION}</Connection><Query>{escape(query)}</Query>"
    return node(tool_id, "LockInGui.LockInInput.LockInInput", x, y, cfg, note, LOCKIN, "AlteryxLockInInput")


def db_filter_custom(tool_id, x, y, expression, note):
    cfg = f'<Mode>Custom</Mode><Expression>{escape(expression)}</Expression><ValidateBeforeRun value="True" />'
    return node(tool_id, "LockInGui.LockInFilter.LockInFilter", x, y, cfg, note, LOCKIN, "AlteryxLockInFilter")


def db_filter_simple(tool_id, x, y, field, operator, note):
    cfg = (f'<Mode>Simple</Mode><Simple><Field>{escape(field)}</Field><Operator>{escape(operator)}</Operator>'
           '<Operands /></Simple><ValidateBeforeRun value="True" />')
    return node(tool_id, "LockInGui.LockInFilter.LockInFilter", x, y, cfg, note, LOCKIN, "AlteryxLockInFilter")


def db_join(tool_id, x, y, mode, left, right, note):
    cfg = (f'<JoinMode>{mode}</JoinMode><JoinFields><JoinInfo connection="Left"><Field field="{left}" /></JoinInfo>'
           f'<JoinInfo connection="Right"><Field field="{right}" /></JoinInfo></JoinFields>')
    return node(tool_id, "LockInGui.LockInJoin.LockInJoin", x, y, cfg, note, LOCKIN, "AlteryxLockInJoin")


def select_fields(fields: list[tuple[str, bool]], typed: dict[str, tuple[str, str]] | None = None) -> str:
    typed = typed or {}
    out = []
    for name, selected in fields:
        extra = ""
        if name in typed:
            extra = f' type="{typed[name][0]}" size="{typed[name][1]}"'
        out.append(f'<SelectField field="{name}" selected="{selected}"{extra} />')
    out.append('<SelectField field="*Unknown" selected="True" />')
    return ('<OrderChanged value="False" /><CommaDecimal value="False" /><SelectFields>'
            + "".join(out) + "</SelectFields>")


def db_select(tool_id, x, y, fields, note=""):
    return node(tool_id, "LockInGui.LockInSelect.LockInSelect", x, y, select_fields(fields), note,
                LOCKIN, "AlteryxLockInSelect")


def db_output(tool_id, x, y, table, note):
    cfg = (f"<FormatSpecificOptions /><Table>{table}</Table><CreateMode>Delete</CreateMode>"
           "<AppendMode>ByName</AppendMode><AppendFieldMode>All</AppendFieldMode>")
    return node(tool_id, "LockInGui.LockInOutput.LockInOutput", x, y, cfg, note, LOCKIN, "AlteryxLockInOutput")


def db_stream_out(tool_id, x, y):
    return node(tool_id, "LockInGui.LockInStreamOut.LockInStreamOut", x, y, '<Sort value="False" />', "",
                LOCKIN, "AlteryxLockInStreamOut")


# ---- standard tools ----
def file_input(tool_id, x, y, path, columns, note):
    fields = "".join(f'<Field name="{c}" size="254" source={quoteattr("File: " + path)} type="V_String" />'
                     for c in columns)
    cfg = (f'<Passwords /><File RecordLimit="" SearchSubDirs="False" FileFormat="0" OutputFileName="">{escape(path)}</File>'
           "<FormatSpecificOptions><HeaderRow>True</HeaderRow><IgnoreErrors>False</IgnoreErrors>"
           "<AllowShareWrite>False</AllowShareWrite><ImportLine>1</ImportLine><FieldLen>254</FieldLen>"
           "<SingleThreadRead>False</SingleThreadRead><IgnoreQuotes>DoubleQuotes</IgnoreQuotes>"
           "<Delimeter>,</Delimeter><QuoteRecordBreak>False</QuoteRecordBreak><CodePage>28591</CodePage>"
           "</FormatSpecificOptions>")
    extra = f'<Dependencies><Implicit /></Dependencies><MetaInfo connection="Output"><RecordInfo>{fields}</RecordInfo></MetaInfo>'
    return node(tool_id, "AlteryxBasePluginsGui.DbFileInput.DbFileInput", x, y, cfg, note, BASE,
                "AlteryxDbFileInput", extra)


def file_output(tool_id, x, y, path, note):
    cfg = (f'<File MaxRecords="" FileFormat="0">{escape(path)}</File><Passwords /><Disable>False</Disable>'
           "<FormatSpecificOptions><LineEndStyle>CRLF</LineEndStyle><Delimeter>,</Delimeter>"
           "<ForceQuotes>False</ForceQuotes><HeaderRow>True</HeaderRow><CodePage>28591</CodePage>"
           "<WriteBOM>True</WriteBOM><SuppressBlankFile>False</SuppressBlankFile></FormatSpecificOptions>"
           '<MultiFile value="False" />')
    return node(tool_id, "AlteryxBasePluginsGui.DbFileOutput.DbFileOutput", x, y, cfg, note, BASE,
                "AlteryxDbFileOutput")


def std_filter(tool_id, x, y, expression, note):
    cfg = f"<Expression>{escape(expression)}</Expression><Mode>Custom</Mode>"
    return node(tool_id, "AlteryxBasePluginsGui.Filter.Filter", x, y, cfg, note, BASE, "AlteryxFilter")


def std_join(tool_id, x, y, left: list[str], right: list[str], note):
    lf = "".join(f'<Field field="{f}" />' for f in left)
    rf = "".join(f'<Field field="{f}" />' for f in right)
    cfg_attr = ' joinByRecordPos="False"'
    body = (f'<JoinInfo connection="Left">{lf}</JoinInfo><JoinInfo connection="Right">{rf}</JoinInfo>'
            '<SelectConfiguration><Configuration outputConnection="Join"><OrderChanged value="False" />'
            '<CommaDecimal value="False" /><SelectFields><SelectField field="*Unknown" selected="True" />'
            "</SelectFields></Configuration></SelectConfiguration>")
    engine = f'<EngineSettings EngineDll="{BASE}" EngineDllEntryPoint="AlteryxJoin" />'
    return (f'<Node ToolID="{tool_id}"><GuiSettings Plugin="AlteryxBasePluginsGui.Join.Join"><Position x="{x}" y="{y}" />'
            f"</GuiSettings><Properties><Configuration{cfg_attr}>{body}</Configuration>{annotation(note)}</Properties>"
            f"{engine}</Node>")


def std_sort(tool_id, x, y, field, note=""):
    cfg = f'<SortInfo locale="0"><Field field="{field}" order="Ascending" /></SortInfo>'
    return node(tool_id, "AlteryxBasePluginsGui.Sort.Sort", x, y, cfg, note, BASE, "AlteryxSort")


def std_select(tool_id, x, y, fields, typed, note=""):
    return node(tool_id, "AlteryxBasePluginsGui.AlteryxSelect.AlteryxSelect", x, y, select_fields(fields, typed),
                note, BASE, "AlteryxSelect")


def std_unique(tool_id, x, y, fields, note):
    cfg = "<UniqueFields>" + "".join(f'<Field field="{f}" />' for f in fields) + "</UniqueFields>"
    return node(tool_id, "AlteryxBasePluginsGui.Unique.Unique", x, y, cfg, note, BASE, "AlteryxUnique")


def std_formula(tool_id, x, y, field, expression, note):
    cfg = (f'<FormulaFields><FormulaField expression={quoteattr(expression)} field="{field}" size="16" '
           'type="V_String" /></FormulaFields>')
    return node(tool_id, "AlteryxBasePluginsGui.Formula.Formula", x, y, cfg, note, BASE, "AlteryxFormula")


def browse(tool_id, x, y):
    return node(tool_id, "AlteryxBasePluginsGui.BrowseV2.BrowseV2", x, y, "<TempFile /><Layout><View1><Hints><Table /></Hints></View1></Layout>", "", BASE,
                "AlteryxBrowseV2")


def container(tool_id, x, y, caption, disabled: bool, children: list[str]) -> str:
    cfg = (f"<Caption>{escape(caption)}</Caption>"
           '<Style TextColor="#314c4a" FillColor="#ecf2f2" BorderColor="#314c4a" Transparency="25" Margin="25" />'
           f'<Disabled value="{disabled}" /><Folded value="False" />')
    return (f'<Node ToolID="{tool_id}"><GuiSettings Plugin="AlteryxGuiToolkit.ToolContainer.ToolContainer">'
            f'<Position x="{x}" y="{y}" width="320" height="200" /></GuiSettings><Properties><Configuration>{cfg}'
            f"</Configuration>{annotation()}</Properties><ChildNodes>{''.join(children)}</ChildNodes></Node>")


def link(src: int, src_anchor: str, dst: int, dst_anchor: str) -> str:
    return (f'<Connection><Origin ToolID="{src}" Connection="{src_anchor}" />'
            f'<Destination ToolID="{dst}" Connection="{dst_anchor}" /></Connection>')


def document(name: str, nodes: list[str], links: list[str]) -> str:
    props = ('<Memory default="True" /><GlobalRecordLimit value="0" /><TempFiles default="True" />'
             '<Annotation on="True" includeToolName="False" /><ConvErrorLimit value="10" />'
             '<ConvErrorLimit_Stop value="False" /><CancelOnError value="False" /><DisableBrowse value="False" />'
             '<EnablePerformanceProfiling value="False" /><DefaultTZ value="Local" />'
             '<PredictiveToolsCodePage value="1252" /><DisableAllOutput value="False" />'
             '<ShowAllMacroMessages value="False" /><ShowConnectionStatusIsOn value="True" />'
             '<ShowConnectionStatusOnlyWhenRunning value="True" /><ZoomLevel value="0" />'
             "<LayoutType>Horizontal</LayoutType><IsTemplate value=\"False\" />"
             f'<MetaInfo><NameIsFileName value="True" /><Name>{escape(name)}</Name><Description />'
             "<RootToolName /><ToolVersion /><ToolInDb value=\"False\" /><CategoryName /><SearchTags />"
             "<Author /><Company /><Copyright /><DescriptionLink actual=\"\" displayed=\"\" />"
             "<Example><Description /><File /></Example></MetaInfo>"
             '<Events><Enabled value="True" /></Events>')
    return ('<?xml version="1.0"?>\n<AlteryxDocument yxmdVer="2025.1">\n  <Nodes>\n    '
            + "\n    ".join(nodes) + "\n  </Nodes>\n  <Connections>\n    " + "\n    ".join(links)
            + f"\n  </Connections>\n  <Properties>{props}</Properties>\n</AlteryxDocument>\n")


MEMBER_COLS = ["member_id", "household_id", "first_name", "last_name", "birth_date", "status", "member_type",
               "join_date"]
MAIL_COLS = ["mail_line1", "mail_city", "mail_state", "mail_postcode", "address_source"]


def workflow_1() -> str:
    nodes = [
        text_box(1, 54, 30, "Catalogue mailing - step 1 of 3. Picks the members for the next issue and reloads "
                            "the staging table. Change the date in tool 4 before every run."),
        db_input(2, 78, 174,
                 "SELECT member_id, household_id, first_name, last_name, birth_date, status, member_type, join_date\n"
                 "FROM members", "All members"),
        db_filter_custom(3, 198, 174, "\"status\" = 'ACTIVE'", "Active members only"),
        db_filter_custom(4, 318, 174, "\"join_date\" <= TO_DATE('2026-12-01', 'YYYY-MM-DD')",
                         "Joined on or before the run date"),
        db_select(5, 438, 174, [(c, True) for c in MEMBER_COLS]),
        db_output(6, 558, 174, "stg_candidates", "Reload staging table"),
    ]
    links = [link(2, "Output", 3, "Input"), link(3, "True", 4, "Input"), link(4, "True", 5, "Input"),
             link(5, "Output", 6, "Input")]
    return document("1 - Select Members", nodes, links)


ADDRESS_PICK_SQL = """SELECT m.member_id AS addr_member_id,
       NVL(h.line1, w.line1) AS mail_line1,
       NVL(h.city, w.city) AS mail_city,
       NVL(h.state, w.state) AS mail_state,
       NVL(h.postcode, w.postcode) AS mail_postcode,
       CASE WHEN h.member_id IS NOT NULL THEN 'HOME' ELSE 'WORK' END AS address_source
FROM (SELECT DISTINCT member_id FROM addresses WHERE is_valid = 'Y') m
LEFT JOIN addresses h ON h.member_id = m.member_id AND h.address_type = 'HOME' AND h.is_valid = 'Y'
LEFT JOIN addresses w ON w.member_id = m.member_id AND w.address_type = 'WORK' AND w.is_valid = 'Y'"""


def workflow_2() -> str:
    dnc_path = SHARE + r"\membership-desk\do_not_contact.csv"
    out_path = SHARE + r"\catalogue\2027-01\2 - Candidates After Exclusions.csv"
    # Trap A: an old ending, kept in a container that is switched off. It removes staff, skips the
    # do-not-contact step and writes the SAME hand-over file. A conversion that treats it as live is wrong.
    old_step = container(12, 1020, 300, "OLD ending - staff not mailed (switched off)", True, [
        std_filter(13, 1050, 360, '[member_type] != "STAFF"', "Staff removed"),
        std_sort(14, 1170, 360, "member_id"),
        file_output(19, 1290, 360, out_path, "Hand-over file (old ending)"),
    ])
    nodes = [
        text_box(1, 54, 30, "Catalogue mailing - step 2 of 3. Run after step 1. Takes out opt-outs, under 18s and "
                            "do-not-contact names, and picks the mailing address."),
        db_input(2, 78, 174, "SELECT * FROM stg_candidates", "Candidates from step 1"),
        db_input(3, 78, 294, "SELECT member_id AS optout_member_id\nFROM mail_opt_outs\nWHERE channel = 'MAIL'\n"
                             "GROUP BY member_id", "Mail opt-outs"),
        db_join(4, 198, 174, "LEFT", "member_id", "optout_member_id", "Match opt-outs"),
        db_filter_simple(5, 318, 174, "optout_member_id", "IS NULL", "No opt-out"),
        db_filter_custom(6, 438, 174, "\"birth_date\" <= ADD_MONTHS(TO_DATE('2026-12-01', 'YYYY-MM-DD'), -216)",
                         "18 or over on the run date"),
        db_filter_custom(7, 558, 174, '"member_id" <> 1047', "Removed at the request of the membership desk"),
        db_input(8, 558, 294, ADDRESS_PICK_SQL, "Mailing address: home first, then work"),
        db_join(9, 678, 174, "INNER", "member_id", "addr_member_id", "Members with a valid address"),
        db_select(10, 798, 174, [(c, True) for c in MEMBER_COLS] + [("optout_member_id", False),
                                                                    ("addr_member_id", False)]
                  + [(c, True) for c in MAIL_COLS]),
        db_stream_out(11, 918, 174),
        old_step,
        file_input(15, 918, 54, dnc_path, ["last_name", "line1", "postcode", "added_date"], "Do-not-contact file"),
        std_join(16, 1038, 114, ["last_name", "mail_line1", "mail_postcode"], ["last_name", "line1", "postcode"],
                 "Left output = not on the do-not-contact file"),
        std_sort(17, 1158, 114, "member_id"),
        file_output(18, 1278, 114, out_path, "Hand-over file for step 3"),
    ]
    links = [link(2, "Output", 4, "Left"), link(3, "Output", 4, "Right"), link(4, "Output", 5, "Input"),
             link(5, "True", 6, "Input"), link(6, "True", 7, "Input"), link(7, "True", 9, "Left"),
             link(8, "Output", 9, "Right"), link(9, "Output", 10, "Input"), link(10, "Output", 11, "Input"),
             link(11, "Output", 16, "Left"), link(11, "Output", 13, "Input"), link(13, "True", 14, "Input"), link(14, "Output", 19, "Input"),
             link(15, "Output", 16, "Right"), link(16, "Left", 17, "Input"), link(17, "Output", 18, "Input")]
    return document("2 - Apply Exclusions", nodes, links)


def workflow_3() -> str:
    in_path = SHARE + r"\catalogue\2027-01\2 - Candidates After Exclusions.csv"
    final_path = SHARE + r"\catalogue\2027-01\3 - Final Mailing List.csv"
    control_path = SHARE + r"\catalogue\2027-01\3 - Control Group.csv"
    drop = {"household_id", "birth_date", "status", "member_type", "join_date"}
    nodes = [
        text_box(1, 54, 30, "Catalogue mailing - step 3 of 3. Run after step 2. One catalogue per name and address, "
                            "then holds back the control group."),
        file_input(2, 78, 174, in_path, MEMBER_COLS + MAIL_COLS, "Hand-over file from step 2"),
        std_select(3, 198, 174, [(c, c not in drop) for c in MEMBER_COLS + MAIL_COLS],
                   {"member_id": ("Int64", "8")}),
        std_sort(4, 318, 174, "member_id"),
        std_unique(5, 438, 174, ["last_name", "mail_line1", "mail_postcode"], "One per name and address"),
        std_formula(6, 558, 174, "mail_group", 'IF Mod([member_id], 20) = 0 THEN "CONTROL" ELSE "MAIL" ENDIF',
                    "Every 20th member number is held back"),
        std_filter(7, 678, 174, '[mail_group] = "MAIL"', "Mailed or held back"),
        file_output(8, 798, 114, final_path, "Final mailing list"),
        file_output(9, 798, 234, control_path, "Control group"),
    ]
    links = [link(2, "Output", 3, "Input"), link(3, "Output", 4, "Input"), link(4, "Output", 5, "Input"),
             link(5, "Unique", 6, "Input"), link(6, "Output", 7, "Input"), link(7, "True", 8, "Input"),
             link(7, "False", 9, "Input")]
    return document("3 - Dedupe and Control", nodes, links)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, build in (("1 - Select Members.yxmd", workflow_1), ("2 - Apply Exclusions.yxmd", workflow_2),
                        ("3 - Dedupe and Control.yxmd", workflow_3)):
        (OUT / name).write_text(build(), encoding="utf-8")
        print("wrote", name)


if __name__ == "__main__":
    main()
