"""The PHP rules: what they report, and the safe ways of writing the same thing."""

import pytest

pytest.importorskip("tree_sitter_php")

from tokenwise.analyzers import code_findings  # noqa: E402
from tokenwise.health import task_for  # noqa: E402
from tokenwise.php_security import security_hits  # noqa: E402


def rules(body: str) -> list[str]:
    return [
        h.rule for h, _ in security_hits(f"<?php\nfunction f($db, $id, $name) {{\n{body}\n}}\n")
    ]


@pytest.mark.parametrize(
    ("body", "rule"),
    [
        ("$db->query(\"SELECT * FROM t WHERE a = '$name'\");", "sql-injection"),
        ("mysqli_query($db, 'DELETE FROM t WHERE a = ' . $id);", "sql-injection"),
        ('$q = "SELECT * FROM t";\n$q .= " WHERE a = $id";\n$db->query($q);', "sql-injection"),
        ("$db->prepare(\"SELECT * FROM t WHERE a = {$_GET['a']} AND b = ?\");", "sql-injection"),
        ("$db->query(sprintf('SELECT * FROM t WHERE a = %s', $name));", "sql-injection"),
        ('$db->query("SELECT * FROM " . $_GET["table"]);', "sql-injection"),
        ("system('ls ' . $name);", "shell-command"),
        ("$out = `ls $name`;", "shell-command"),
        ("echo '<b>' . $_GET['q'] . '</b>';", "unsafe-html"),
        ("$q = trim($_POST['q'] ?? '');\necho \"Merhaba $q\";", "unsafe-html"),
        ("print $_COOKIE['a'];", "unsafe-html"),
        ("include $_GET['page'] . '.php';", "unsafe-include"),
        ("eval($name);", "dynamic-code"),
        ("$x = unserialize($name);", "unsafe-deserialize"),
    ],
)
def test_risky_places_are_found_once(body, rule):
    assert rules(body) == [rule]


@pytest.mark.parametrize(
    "body",
    [
        "$s = $db->prepare('SELECT * FROM t WHERE a = ?');\n$s->bind_param('i', $id);",
        '$id = intval($_GET["id"]);\n$db->query("SELECT * FROM t WHERE a = $id");',
        '$db->query("SELECT * FROM t LIMIT " . (int) $id);',
        "$n = $db->real_escape_string($name);\n$db->query(\"SELECT * FROM t WHERE a = '$n'\");",
        '$in = implode(",", array_map("intval", $id));\n$db->query("SELECT * FROM t WHERE a IN ($in)");',
        '$db->query("SELECT * FROM {$this->table} WHERE a = 1");',
        '$db->query("SELECT * FROM " . DB_TABLE);',
        '$order = $id ? "a" : "b";\n$db->query("SELECT * FROM t ORDER BY $order");',
        "system('ls ' . escapeshellarg($name));",
        "echo htmlspecialchars($_GET['q']);",
        "echo $name;",
        "echo $_GET['page'] === 'a' ? 'active' : '';",
        "include 'db.php';",
        "$x = unserialize($name, ['allowed_classes' => false]);",
        "// $db->query('SELECT ' . $id);",
    ],
)
def test_safe_ways_are_not_reported(body):
    assert rules(body) == []


def test_short_echo_pages_and_helper_functions():
    page = (
        "<p><?= $_GET['q'] ?></p>\n<?php\n"
        "function run($db, $sql) {\n    return $db->query($sql);\n}\n"
        'run($db, "SELECT * FROM t WHERE a = \'" . $_POST["a"] . "\'");\n'
    )
    assert [(h.line, h.rule, where) for h, where in security_hits(page)] == [
        (1, "unsafe-html", "<module>"),
        (6, "sql-injection", "<module>"),
    ]


def test_findings_get_advice_for_php():
    source = "<?php echo $_GET['q'];\nsystem('ls ' . $_GET['q']);\n"
    found = code_findings("a.php", source)
    assert [f.rule for f in found] == ["unsafe-html", "shell-command"]
    texts = [task_for({**f.__dict__, "id": 1})["request"] for f in found]
    assert "htmlspecialchars()" in texts[0] and "escapeshellarg()" in texts[1]
