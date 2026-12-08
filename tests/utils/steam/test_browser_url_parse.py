from app.utils.steam.steambrowser.browser import (
    parse_publishedfileid_from_url,
    resolve_workshop_page_mode,
    toolbar_add_to_list_visible,
)


class TestParsePublishedfileidFromUrl:
    def test_url_with_searchtext(self) -> None:
        url = (
            "https://steamcommunity.com/sharedfiles/filedetails/?id=111&searchtext=test"
        )
        assert parse_publishedfileid_from_url(url) == "111"


class TestResolveWorkshopPageMode:
    def test_workshop_collection_detail(self) -> None:
        url = "https://steamcommunity.com/workshop/filedetails/?id=99999"
        assert resolve_workshop_page_mode(url) == "detail"


class TestToolbarAddToListVisible:
    def test_mod_detail_page(self) -> None:
        url = "https://steamcommunity.com/sharedfiles/filedetails/?id=1234567890"
        assert toolbar_add_to_list_visible(url) is True

    def test_browse_page(self) -> None:
        url = (
            "https://steamcommunity.com/workshop/browse/?appid=294100"
            "&browsesort=trend&section=readytouseitems&p=2"
        )
        assert toolbar_add_to_list_visible(url) is False
