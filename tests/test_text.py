from parsel import Selector

from crawlforge_mcp.text import clean_html, html_to_text


def text(html):
    return html_to_text(Selector(text=html))


def test_inline_tags_do_not_split_words():
    assert text("<p>a <b>bold</b>er\n word</p><p>next</p>") == "a bolder word\nnext"


def test_hidden_parts_are_dropped_but_text_after_them_is_kept():
    assert text("<body>a<!-- no --><style>no</style><script>no</script> b") == "a b"


def test_table_rows_stay_on_one_line():
    assert text("<table><tr><td>A</td><td>1</td></tr><tr><td>B</td></tr></table>") == "A 1\nB"


def test_empty_and_deeply_nested_pages():
    assert text("") == ""
    assert "deep" in text("<div>" * 200 + "deep")


def test_clean_html_drops_comments_and_scripts_but_keeps_the_text_after_them():
    html = "<!-- a --><html><body><p>1<!-- b -->2<script>x</script>3</p></body></html><!-- c -->"
    assert clean_html(Selector(text=html)) == "<body><p>123</p></body>"
