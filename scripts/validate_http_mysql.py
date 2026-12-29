"""Exercise actual customer/BOM HTTP routes with MySQL and rollback-only fixtures.

Uses an in-process ASGI transport, not an externally running server. JWT identity
is overridden; route validation, pagination, services, SQL and serialization are real.
"""
import asyncio

import httpx
from fastapi import FastAPI

from backend.common.security.jwt import DependsJwtAuth
from backend.database.db import async_db_session, async_engine, get_db
from backend.plugin.bom.api.v1.mes.bom import router as bom_router
from backend.plugin.customer.api.v1.erp.customer import router as customer_router
from backend.plugin.demo.service.demo_service import demo_service


async def validate():
    async with async_db_session() as db:
        transaction = await db.begin()
        try:
            data = await demo_service._ensure_master_data(db)
            bom, _ = await demo_service._ensure_definition(db, data)
            app = FastAPI()
            app.include_router(customer_router, prefix='/api/v1/erp/customer')
            app.include_router(bom_router, prefix='/api/v1/mes/bom')

            async def session():
                yield db

            async def identity():
                return 'rollback-test-identity'

            app.dependency_overrides[get_db] = session
            app.dependency_overrides[DependsJwtAuth.dependency] = identity
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                cases = [
                    ('/api/v1/erp/customer', {'keyword': data['customer'].customer_code}, data['customer'].id),
                    ('/api/v1/mes/bom', {'product_material_id': data['finished'].id, 'keyword': bom.bom_code}, bom.id),
                ]
                for path, filters, expected_id in cases:
                    response = await client.get(path, params={'page': 1, 'size': 20, **filters})
                    assert response.status_code == 200, response.text
                    body = response.json()
                    assert body['code'] == 200, body
                    page = body['data']
                    assert page['total'] >= 1 and page['page'] == 1 and page['size'] == 20, page
                    assert expected_id in [int(item['id']) for item in page['items']], page
                    assert page['links']['self'], page
                    empty = await client.get(path, params={'page': 999999, 'size': 20, **filters})
                    assert empty.status_code == 200 and empty.json()['data']['items'] == [], empty.text
                    for invalid in ({'page': 0}, {'size': 201}):
                        response = await client.get(path, params={**filters, **invalid})
                        assert response.status_code == 422, response.text
                    print(f'HTTP_MYSQL_ROUTE_OK {path} populated+empty+invalid-pagination')
        finally:
            await transaction.rollback()
            print('HTTP_MYSQL_ROLLBACK_OK')
    print('HTTP_MYSQL_ACCEPTANCE_OK')


async def main():
    try:
        await validate()
    finally:
        await async_engine.dispose()


if __name__ == '__main__':
    asyncio.run(main())
