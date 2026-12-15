import pytest
from conftest import fixture
from mcp.server.mcpserver.exceptions import ToolError

from darmankade_mcp import directory

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("props", ["null", "[]"])
async def test_invalid_page_props(site, props):
    site["/page"] = '<script id="__NEXT_DATA__">{"props":{"pageProps":' + props + "}}</script>"
    with pytest.raises(ToolError):
        await directory._page(directory.SITE + "/page")


async def test_city_and_specialty_match(client, site):
    site["/ActiveCities/GetActiveCities"] = fixture("cities.json")
    site["/b/Tehran/"] = fixture("specialties.html")
    result = (await client.call_tool("dm_cities", {"query": "تهر"})).structured_content
    assert result["cities"] == [{"name": "تهران", "city": "Tehran"}]
    assert site.calls[-1].url.host == "gw.darmankade.com"
    result = (await client.call_tool("dm_specialties", {"query": "derm"})).structured_content
    assert result["specialties"] == [{"name": "پوست و مو", "specialty": "dermatologist"}]
    all_items = (await client.call_tool("dm_specialties", {})).structured_content
    assert all_items["total"] == 2
    assert len(site.calls) == 2


async def test_neighborhood_and_providers(client, site):
    site["/b/Tehran/dermatologist/"] = fixture("doctors.html")
    site["/b/Tehran/z/pasdaran/dermatologist/"] = fixture("area.html")
    args = {"specialty": "dermatologist"}
    areas = (await client.call_tool("dm_neighborhoods", args)).structured_content["areas"]
    assert areas[0] == {"area": "pasdaran", "name": "پاسداران"}
    result = (await client.call_tool("dm_doctors", args)).structured_content
    assert result["total"] == 343 and result["page"] == 1
    card = result["doctors"][0]
    assert card["doctor_id"] == 425186 and card["sponsored"] is False
    assert card["rating"] == 5 and card["url"].endswith("/doctor/425186/")
    zone = (await client.call_tool("dm_doctors", dict(args, area="pasdaran"))).structured_content
    assert zone["page"] == 1 and zone["doctors"][0]["doctor_id"] == 156
    site["/b/Tehran/dermatologist/"] = fixture("doctors.html").replace('"page": 1', '"page": 2')
    second = (await client.call_tool("dm_doctors", dict(args, page=2))).structured_content
    assert second["page"] == 2
    assert site.calls[-1].url.params["page"] == "2"


@pytest.mark.parametrize(
    "path,body,area",
    [
        ("/b/Tehran/dermatologist/", fixture("doctors.html"), None),
        ("/b/Tehran/z/pasdaran/dermatologist/", fixture("area.html"), "pasdaran"),
        ("/b/Tehran/dermatologist/", fixture("doctors.html").replace('"page": 1, ', ""), None),
    ],
)
async def test_doctors_reject_substituted_or_unknown_page(client, site, path, body, area):
    site[path] = body
    result = await client.call_tool("dm_doctors", {"specialty": "dermatologist", "area": area, "page": 2})
    assert result.is_error and "requested page" in result.content[0].text


@pytest.mark.parametrize("bad_id", ["0", "true", "10000000000"])
async def test_no_unusable_provider_links(client, site, bad_id):
    site["/b/Tehran/dermatologist/"] = fixture("doctors.html").replace(
        '"providerId": 425186', f'"providerId": {bad_id}'
    )
    result = await client.call_tool("dm_doctors", {"specialty": "dermatologist"})
    assert result.structured_content["doctors"] == []


async def test_true_is_not_doctor_one(client, site):
    site["/doctor/1/"] = fixture("doctor.html").replace('"id": 425186', '"id": true')
    assert (await client.call_tool("dm_doctor", {"doctor_id": 1})).is_error


async def test_public_profile_and_centers_only(client, site):
    site["/doctor/425186/"] = fixture("doctor.html").replace(
        '"firstName":', '"email":"private@example.invalid","firstName":'
    )
    args = {"doctor_id": 425186}
    result = await client.call_tool("dm_doctor", args)
    doctor = result.structured_content
    assert doctor["name"] == "نام نمونه" and doctor["specialty"] == "پوست و مو"
    assert doctor["rating"] == 5 and doctor["stars"]["five"] == 52 and doctor["comments"] == 49
    assert "private" not in result.content[0].text
    centers = (await client.call_tool("dm_centers", args)).structured_content["centers"]
    assert centers[0]["weekdays"] == ["tuesday", "thursday"]
    assert centers[0]["city"] == "تهران"
    assert len(site.calls) == 1


@pytest.mark.parametrize(
    "tool,args",
    [
        ("dm_doctors", {"specialty": "../private"}),
        ("dm_doctors", {"specialty": "general", "area": "."}),
        ("dm_neighborhoods", {"specialty": "cardiologist", "city": "//host"}),
        ("dm_doctor", {"doctor_id": -2}),
        ("dm_centers", {"doctor_id": 0}),
        ("dm_doctors", {"specialty": "dentist", "page": 0}),
    ],
)
async def test_bad_arguments(client, site, tool, args):
    assert (await client.call_tool(tool, args)).is_error
    assert not site.calls


@pytest.mark.parametrize(
    "body",
    ["not site data", '<script id="__NEXT_DATA__">{}</script>', fixture("specialties.html"), fixture("doctor.html")],
)
async def test_incomplete_or_wrong_profile(client, site, body):
    site["/doctor/123/"] = body
    assert (await client.call_tool("dm_doctor", {"doctor_id": 123})).is_error
