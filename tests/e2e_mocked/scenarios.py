from dualai.browser.fake_browser import FakeBrowser, FakePage
from dualai.schemas.observation import Interactable


def github_new_issue_scenario(
    *,
    final_issue_url: str = "https://github.com/octocat/hello-world/issues/42",
) -> FakeBrowser:
    new_issue = FakePage(
        url="https://github.com/octocat/hello-world/issues/new",
        title="New Issue · octocat/hello-world",
        interactables=[
            Interactable(index=0, role="textbox", name="Title", value=""),
            Interactable(index=1, role="textbox", name="Comment", value=""),
            Interactable(index=2, role="button", name="Submit new issue"),
        ],
        extractables={},
    )
    submitted = FakePage(
        url=final_issue_url,
        title="My issue · Issue #42",
        interactables=[
            Interactable(index=0, role="link", name="Permalink"),
        ],
        extractables={0: {"href": final_issue_url}},
    )
    home = FakePage(url="https://github.com", title="GitHub", interactables=[])
    return FakeBrowser(
        initial_page=home,
        pages={new_issue.url: new_issue, submitted.url: submitted},
        transitions={("click", 2): submitted},
    )
