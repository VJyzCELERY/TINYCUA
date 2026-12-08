import pytest

from tinycua.store.db import Database


@pytest.fixture
async def db(tmp_path):
    database = await Database.open(tmp_path / "tinycua.db")
    yield database
    await database.close()
