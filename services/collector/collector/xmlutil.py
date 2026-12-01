"""Helpers XML tolérants aux namespaces (les dépôts SEC/HATVP en changent souvent)."""
from lxml import etree


def parse_xml(data: bytes) -> etree._Element:
    parser = etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False, no_network=True)
    return etree.fromstring(data, parser=parser)


def local(el: etree._Element) -> str:
    return etree.QName(el).localname if isinstance(el.tag, str) else ""


def children(el: etree._Element, name: str) -> list[etree._Element]:
    return [c for c in el if local(c) == name]


def find(el: etree._Element | None, *path: str) -> etree._Element | None:
    """find(el, 'a', 'b') : premier descendant direct a/b (namespaces ignorés)."""
    cur = el
    for p in path:
        if cur is None:
            return None
        cur = next((c for c in cur if local(c) == p), None)
    return cur


def text_of(el: etree._Element | None, *path: str) -> str | None:
    node = find(el, *path) if path else el
    if node is None or node.text is None:
        return None
    t = node.text.strip()
    return t or None


def iter_local(el: etree._Element, name: str):
    for node in el.iter():
        if local(node) == name:
            yield node
