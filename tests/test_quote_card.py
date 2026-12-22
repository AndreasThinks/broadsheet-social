from html.parser import HTMLParser

from fasthtml.common import to_xml

from crossposter.models import Account, Media, Post, Segment
from crossposter.ui import quote_card


class _NestedLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.depth = self.worst = 0

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.depth += 1
            self.worst = max(self.worst, self.depth)

    def handle_endtag(self, tag):
        if tag == "a":
            self.depth -= 1


def test_quote_with_links_inside_has_no_link_in_a_link():
    # A link inside a link makes browsers end the outer one early, which split the quoted text out of its box.
    author = Account(network="bluesky", id="did:plc:q", handle="reckless.bsky.social", display_name="nilay patel")
    quoted = Post(network="bluesky", id="q1", account_id="acct", author=author, created_at=0,
                  text=[Segment("text", "Excellent interview with "),
                        Segment("mention", "@meredithmeredith.bsky.social", target="meredithmeredith.bsky.social"),
                        Segment("text", " about AI agents "),
                        Segment("link", "youtube.com/watch", href="https://www.youtube.com/watch?v=x")],
                  media=[Media("image", url="https://cdn.example/a.jpg")])
    outer = Post(network="bluesky", id="p1", account_id="acct", author=author, created_at=0, quote=quoted)
    html = to_xml(quote_card(outer))
    parser = _NestedLinks()
    parser.feed(html)
    assert parser.worst == 1
    assert 'class="quote"' in html and 'data-href="/thread?key=' in html
    assert "@meredithmeredith.bsky.social" in html and "youtube.com/watch" in html
