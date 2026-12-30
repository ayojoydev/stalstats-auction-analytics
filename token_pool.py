"""Shared token pool for both auction collectors. No credentials in diagnostics."""
import asyncio
import os
import time
import httpx

class Pool:
    def __init__(self, tokens, interval=1.0, concurrency=2):
        self.tokens=list(dict.fromkeys(t.strip() for t in tokens if t.strip()))
        self.ready=[0.0]*len(self.tokens)
        self.disabled=set()
        self.lock=asyncio.Lock()
        self.slots=asyncio.Semaphore(concurrency)
        self.interval=interval
        self.client=None

    async def get(self,url,**kwargs):
        async with self.slots:
            for attempt in range(max(4,len(self.tokens)*2)):
                async with self.lock:
                    available=[i for i in range(len(self.tokens)) if i not in self.disabled]
                    if not available:
                        raise RuntimeError('No usable API tokens')
                    i=min(available,key=lambda j:self.ready[j])
                    start=max(time.monotonic(),self.ready[i])
                    self.ready[i]=start+self.interval
                await asyncio.sleep(max(0,start-time.monotonic()))
                if self.client is None:
                    self.client=httpx.AsyncClient(timeout=30)
                response=await self.client.get(url,headers={'Authorization':'Bearer '+self.tokens[i]},**kwargs)
                if response.status_code==401:
                    self.disabled.add(i)
                    continue
                if response.status_code==429:
                    try:delay=max(1,float(response.headers.get('Retry-After','60')))
                    except ValueError:delay=60
                    async with self.lock:
                        self.ready[i]=max(self.ready[i],time.monotonic()+delay)
                    continue
                if response.status_code in (500,502,503,504):
                    await asyncio.sleep(min(2**attempt,30))
                    continue
                return response
            raise RuntimeError('API retry budget exhausted')

_pool=None
def shared_pool():
    global _pool
    if _pool is None:
        tokens=os.environ.get('STALCRAFT_USER_TOKENS','').split(',')
        if not any(t.strip() for t in tokens):
            tokens=[os.environ.get('STALCRAFT_TOKEN','')]
        _pool=Pool(tokens,interval=max(0.1,float(os.environ.get('AUCTION_TOKEN_INTERVAL','1'))),concurrency=max(1,int(os.environ.get('AUCTION_CONCURRENCY','2'))))
    return _pool

_reload_lock=asyncio.Lock()
_last_load=0.0

async def configured_pool():
    global _last_load, _pool
    pool=shared_pool()
    if not (os.environ.get('STALSTATS_DATABASE_URL') or os.environ.get('STALSTATS_CONFIG_FILE')):
        return pool
    async with _reload_lock:
        if time.monotonic()-_last_load>=60:
            import stalstats_tokens
            tokens=await asyncio.to_thread(stalstats_tokens.load_tokens)
            async with pool.lock:
                previous={token:(pool.ready[i],i in pool.disabled) for i,token in enumerate(pool.tokens)}
                replacement=Pool(tokens,interval=pool.interval,concurrency=2)
                replacement.slots=pool.slots
                replacement.client=pool.client
                replacement.ready=[previous.get(t,(0,False))[0] for t in tokens]
                replacement.disabled={i for i,t in enumerate(tokens) if previous.get(t,(0,False))[1]}
                _pool=replacement
                pool=replacement
            _last_load=time.monotonic()
    return _pool

class Client:
    async def __aenter__(self):return self
    async def __aexit__(self,*args):pass
    async def get(self,url,**kwargs):
        pool=await configured_pool()
        return await pool.get(url,**kwargs)
