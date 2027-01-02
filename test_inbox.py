import os
import secrets
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import inbox
import main


class Inbox(unittest.TestCase):
    def test_scoped_live_feed(self):
        path=Path(self.enterContext(tempfile.TemporaryDirectory()))/'test.sqlite'
        pw=secrets.token_hex(18)
        origin='http://127.0.0.1:8140'
        self.enterContext(patch.multiple(main,DB=path,PASSWORD=pw))
        self.enterContext(patch.dict(os.environ,HUB_ORIGIN=origin,SSO_DESK_KEY='a'*64,SSO_FLOW_KEY='b'*64))
        self.enterContext(patch.object(main,'refresh'))
        client=self.enterContext(TestClient(main.app))

        def login(name):
            token=client.post('/api/login',json=dict(username=name,password=pw)).raise_for_status().json()['token']
            return dict(Authorization='Bearer '+token,Origin=origin)

        now=int(time.time())
        owner=login('admin')
        with closing(sqlite3.connect(path)) as db,db:
            db.execute("INSERT INTO alerts(at,product,kind) VALUES(?,'desk','offline')",(now,))
        self.assertEqual(client.get('/api/inbox',headers=owner).json()['events'][0]['kind'],'offline')
        for username in ['alice','bob']:
            client.post('/api/users',headers=owner,json=dict(username=username,password=pw,
                grants={'desk':'operator','flow':'admin'})).raise_for_status()
        a,b=login('alice'),login('bob')

        async def lookup(client,pid,user,url,scope,query):
            self.assertEqual((pid,scope,query),('desk','search','Имя'))
            return inbox.search_items(pid,[dict(kind='ticket',obj='42',title='Test',url='drop')])

        with patch.object(inbox,'collect',lookup):
            url='/api/search'
            query=dict(query=' Имя ')
            self.assertEqual(client.post(url,headers={**a,'Origin':'null'},json=query).status_code,403)
            self.assertEqual(client.post(url,headers=a,json=dict(**query,source='crm')).status_code,403)
            self.assertEqual(client.post(url,headers=a,json=dict(query='  ')).status_code,400)
            result=client.post(url,headers=a,json=query).raise_for_status().json()
            self.assertEqual(result['results'],[dict(pid='desk',kind='ticket',obj='42',title='Test')])
            self.assertIsNone(inbox.search_items('desk',[dict(kind='ticket',obj='4&x',title='X')]))
            self.assertIsNone(inbox.search_items('desk',[dict(kind='order',obj='4',title='X')]))

        with patch.object(inbox,'collect',side_effect=TimeoutError):
            result=client.post(url,headers=a,json=query).raise_for_status().json()
            self.assertEqual(result['unavailable'],['desk'])
            self.assertEqual(result['results'],[])

        async def sample(client,pid,user,url):
            if pid=='flow':
                raise TimeoutError
            row=dict(id=1,kind='ticket',obj='42',at=now)
            return [inbox.normalize(pid,'operator',row,now)]

        self.enterContext(patch.object(inbox,'collect',sample))
        def feed(headers):
            result=client.get('/api/inbox',headers=headers).raise_for_status().json()
            self.assertEqual(result['unavailable'],['flow'])
            self.assertEqual(len(result['events']),1)
            return result['events'][0]
        body=dict(ids=[feed(a)['id']])
        self.assertEqual(client.post('/api/inbox/read',headers={**a,'Origin':'null'},json=body).status_code,403)
        client.post('/api/inbox/read',headers=a,json=body).raise_for_status()
        self.assertTrue(feed(a)['seen'])
        self.assertFalse(feed(b)['seen'])
        route='/api/workspace/layout'
        for widgets in ([],['apps','apps'],['admin']):
            self.assertIn(client.post(route,headers=a,json=dict(widgets=widgets)).status_code,(400,422))
        layout=dict(widgets=['tasks','apps'])
        self.assertEqual(client.post(route,headers={**a,'Origin':'null'},json=layout).status_code,403)
        client.post(route,headers=a,json=layout).raise_for_status()
        self.assertEqual(client.get('/api/me',headers=a).json()['widgets'],layout['widgets'])
        self.assertEqual(client.get('/api/me',headers=b).json()['widgets'],inbox.WIDGETS)
        self.assertEqual(client.get('/api/workspace',headers=owner).json(),dict(items=[],unavailable=[]))

    def test_workspace_metadata(self):
        order=dict(obj='ba017639-81a2-42d2-8ab4-91cf44f28ef9',status='active',at=1000,start=1000,
                   finish=4600,kind='schedule',title='Private')
        row=inbox.work_item('crm',order)
        self.assertEqual(row['start'],1000)
        self.assertNotIn('title',row)
        self.assertIsNone(inbox.work_item('crm',{**order,'status':'done'}))
        self.assertIsNone(inbox.work_item('crm',{**order,'start':None}))
        self.assertIsNone(inbox.work_item('desk',order))


class ClientCard(unittest.TestCase):
    def test_scoped_card(self):
        from fastapi import FastAPI, Request
        from uuid import uuid4
        uid,oid,org,foreign=[str(uuid4()) for _ in range(4)]
        cms='1234567890abcdef'
        grants=dict(crm='user@example.org',desk='agent',docs='admin',cms='owner')
        user=dict(grants=grants,id='user')
        async def principal(request:Request):
            return user

        async def collect(client,pid,actor,url,scope,query):
            if pid=='crm':
                self.assertEqual(query,{'client':uid,'offset':0})
                return dict(client=dict(id=uid,name='Анна',notes='private'),org=org,more=False,
                            orders=[dict(id=oid,title='Test',stage='active',at=100,cms=cms)])
            if pid=='desk':
                if query!={'orders':[oid]}:
                    return None
                return dict(more=False,results=[dict(kind='ticket',obj='42',title='Ticket',order=oid)])
            if pid=='docs':
                return dict(more=False,results=[dict(kind='document',obj='5',title='Other',order=foreign)])
            if pid=='cms' and scope=='search' and query==cms:
                return [dict(pid=pid,kind='request',obj=x,title='Site') for x in (cms,'a'*16)]
            raise AssertionError(pid)

        app=FastAPI()
        inbox.install(app,principal,None,lambda p:'http://localhost',{})
        self.enterContext(patch.object(inbox.accounts,'key',return_value='a'*64))
        self.enterContext(patch.object(inbox,'collect',collect))
        client=self.enterContext(TestClient(app))
        headers={'Origin':inbox.accounts.origin()}
        body={'client':uid}
        self.assertEqual(client.post('/api/client',json=body).status_code,403)
        result=client.post('/api/client',json=body,headers=headers).raise_for_status().json()
        self.assertEqual(result['unavailable'],['docs'])
        self.assertEqual([x['obj'] for x in result['orders'][0]['links']],['42',cms])
        self.assertNotIn('private',str(result))
        self.assertNotIn(org,str(result))
        del grants['crm']
        self.assertEqual(client.post('/api/client',json=body,headers=headers).status_code,403)
