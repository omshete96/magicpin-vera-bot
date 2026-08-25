import urllib.request, json
url = "https://generativelanguage.googleapis.com/v1beta/models?key=AIzaSyAauqoGUCplJR4WAQ7FiliTJrWC2Kva3ro"
req = urllib.request.Request(url)
try:
    print(urllib.request.urlopen(req).read().decode())
except urllib.error.HTTPError as e:
    print(e)
    print(e.read().decode())
