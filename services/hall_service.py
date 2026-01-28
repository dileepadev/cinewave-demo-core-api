from models.hall_model import Hall


async def get_halls_service(db):
    halls_cursor = db.halls.find()
    halls = []
    async for hall in halls_cursor:
        hall["_id"] = str(hall["_id"])
        halls.append(Hall(**hall))
    return halls
