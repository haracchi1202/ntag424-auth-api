"""NXP AN12196 Table 4. Only use with 'python server.py demo'."""
import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sample = {"e":"EF963FF7828658A599F3041510671E88", "c":"94EED9EE65337086"}
if __name__ == "__main__":
    for _ in range(2):
        request = Request("http://127.0.0.1:8042/verify",
                          data=json.dumps(sample).encode(),
                          headers={"Content-Type":"application/json"})
        try:
            response = urlopen(request,timeout=5)
        except HTTPError as err:
            response = err
        with response:
            print(response.status, response.read().decode())
