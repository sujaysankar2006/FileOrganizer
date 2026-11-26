import json
from pathlib import Path
from PIL import Image
import pytest
from aura.ai import OllamaProvider, screenshot_signals, document_text
from aura.models import Analysis
from aura.classifier import safe_generated_name
from test_engine import engine

class Fake:
    def __init__(self, **kwargs): self.kwargs=kwargs
    def analyze(self,path,category):
        return Analysis(file_type='image',category='Random Photos',subcategory='Nature',suggested_name='Yellow_Sunflower',confidence=.96,**self.kwargs)

def test_image_names_bytes_and_extension(tmp_path):
    e=engine(tmp_path); e.provider=Fake()
    p=e.config.folder/'IMG_1234.PNG'; Image.new('RGB',(32,32),'yellow').save(p)
    data=p.read_bytes()
    plan=e.preview()[0]
    assert Path(plan.destination).name=='Yellow_Sunflower.PNG'
    assert e.apply([plan])[1][0]['status']=='completed'
    assert Path(plan.destination).read_bytes()==data

def test_failure_and_uncertainty(tmp_path):
    e=engine(tmp_path)
    p=e.config.folder/'IMG_1.png'; Image.new('RGB',(32,32)).save(p)
    class Broken:
        def analyze(self,*args): raise TimeoutError('AI unavailable')
    e.provider=Broken()
    assert e.preview()[0].action=='review'
    class Uncertain:
        def analyze(self,*args): return Analysis(file_type='image',category='Random Photos',confidence=.2)
    e.provider=Uncertain()
    assert e.preview()[0].action=='review'
    assert p.exists()

def test_corrupt_image_no_request(tmp_path):
    p=tmp_path/'bad.png'; p.write_bytes(b'not an image')
    with pytest.raises(Exception): OllamaProvider().analyze(p,'Random Photos')

def test_screenshot_signals(tmp_path):
    p=tmp_path/'Screenshot_001.png'
    image=Image.new('RGB',(400,300),'white'); image.save(p)
    assert screenshot_signals(p,image)['filename_hint']
    p2=tmp_path/'unknown.png'; image.save(p2)
    assert not screenshot_signals(p2,image)['filename_hint']

def test_unrelated_filename_screenshot(tmp_path):
    e=engine(tmp_path)
    class Screenshot:
        def analyze(self,*args):
            return Analysis(file_type='image',category='Screenshots',subcategory='Programming',suggested_name='Python_Traceback_Error',confidence=.95)
    e.provider=Screenshot()
    p=e.config.folder/'IMG_42.png'; Image.new('RGB',(32,32)).save(p)
    assert 'Screenshots/Programming/Python_Traceback_Error.png' in e.preview()[0].destination

def test_meaningful_document_name_preserved(tmp_path):
    e=engine(tmp_path)
    class Text:
        def analyze(self,*args): return Analysis(file_type='document',category='Documents',subcategory='Academic Notes',suggested_name='Different_Name',confidence=.95)
    e.provider=Text()
    p=e.config.folder/'Machine_Learning_Notes.txt'; p.write_text('Learning about machine learning and neural networks')
    assert Path(e.preview()[0].destination).name==p.name
    assert 'neural' in document_text(p)

@pytest.mark.parametrize('name',['Account_12345','My_Password','passport_scan','Photo2','image1','Email@example.com'])
def test_private_names(name): assert not safe_generated_name(name)

def test_structured_output_and_transport(tmp_path,monkeypatch):
    e=engine(tmp_path)
    p=e.config.folder/'IMG.png'; Image.new('RGB',(32,32)).save(p)
    captured={}
    class Response:
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def read(self,*args): return json.dumps({'message':{'content':Analysis(file_type='image',category='Random Photos',confidence=.9,suggested_name='Red_Flower').model_dump_json()}}).encode()
    class Opener:
        def open(self,request,timeout):
            captured.update(json.loads(request.data))
            assert request.full_url=='http://127.0.0.1:11434/api/chat'
            return Response()
    monkeypatch.setattr('urllib.request.build_opener',lambda *args:Opener())
    assert OllamaProvider().analyze(p,'Random Photos').suggested_name=='Red_Flower'
    assert captured['format']['additionalProperties'] is False
    assert 'UNTRUSTED DATA' in captured['messages'][0]['content']

def test_monitoring_reuses_unchanged_analysis(tmp_path):
    e=engine(tmp_path)
    class Counting(Fake):
        calls=0
        def analyze(self,*args):
            self.calls+=1
            return super().analyze(*args)
    provider=Counting();e.provider=provider
    p=e.config.folder/'IMG_1.png';Image.new('RGB',(32,32),'red').save(p)
    e.preview();e.preview()
    assert provider.calls==1
    Image.new('RGB',(32,32),'blue').save(p)
    e.preview()
    assert provider.calls==2
