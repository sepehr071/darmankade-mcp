import pytest

pytestmark = [pytest.mark.live, pytest.mark.anyio]


async def test_live_directory(client):
    cities = (await client.call_tool("dm_cities", {"query": "تهران"})).structured_content
    city = cities["cities"][0]["city"]
    specialties = (await client.call_tool("dm_specialties", {"city": city, "query": "پوست"})).structured_content
    specialty = next(s["specialty"] for s in specialties["specialties"] if s["specialty"] == "dermatologist")
    args = {"specialty": specialty, "city": city}
    areas = (await client.call_tool("dm_neighborhoods", args)).structured_content["areas"]
    area = areas[0]["area"]
    result = (await client.call_tool("dm_doctors", dict(args, area=area))).structured_content
    assert result["doctors"] and result["total"] > 0
    second = (await client.call_tool("dm_doctors", dict(args, page=2))).structured_content
    assert second["page"] == 2 and second["doctors"]


async def test_live_doctor_and_centers(client):
    result = (await client.call_tool("dm_doctors", {"specialty": "dermatologist"})).structured_content
    card = result["doctors"][0]
    args = {"doctor_id": card["doctor_id"]}
    doctor = (await client.call_tool("dm_doctor", args)).structured_content
    assert doctor["doctor_id"] == card["doctor_id"] and doctor["name"]
    assert doctor["url"] == card["url"]
    centers = (await client.call_tool("dm_centers", args)).structured_content
    assert isinstance(centers["centers"], list)
