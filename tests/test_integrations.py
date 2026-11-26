"""Synthetic integration tests; unavailable optional runtimes are explicit skips."""
import threading
import time
from pathlib import Path
import pytest
from PIL import Image
from aura.ai import document_text
from aura.engine import Organizer
from aura.models import Config

def test_docx_extraction(tmp_path):
    docx=pytest.importorskip('docx')
    doc=docx.Document();doc.add_paragraph('Machine learning notes about neural networks and training.')
    path=tmp_path/'notes.docx';doc.save(path)
    assert 'neural networks' in document_text(path)

def test_pdf_extraction(tmp_path):
    pypdf=pytest.importorskip('pypdf')
    from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
    writer=pypdf.PdfWriter();page=writer.add_blank_page(width=300,height=300)
    font=DictionaryObject({NameObject('/Type'):NameObject('/Font'),NameObject('/Subtype'):NameObject('/Type1'),NameObject('/BaseFont'):NameObject('/Helvetica')})
    page[NameObject('/Resources')]=DictionaryObject({NameObject('/Font'):DictionaryObject({NameObject('/F1'):writer._add_object(font)})})
    stream=DecodedStreamObject();stream.set_data(b'BT /F1 12 Tf 20 200 Td (Machine learning notes about neural networks.) Tj ET')
    page[NameObject('/Contents')]=writer._add_object(stream)
    path=tmp_path/'notes.pdf'
    with path.open('wb') as f:writer.write(f)
    assert 'neural networks' in document_text(path)

def test_heic_decode(tmp_path):
    heif=pytest.importorskip('pillow_heif');heif.register_heif_opener()
    path=tmp_path/'image.heic';Image.new('RGB',(64,64),'yellow').save(path)
    with Image.open(path) as im:
        im.load();assert im.size==(64,64)

def test_watchdog_real_event(tmp_path):
    pytest.importorskip('watchdog')
    from aura.watcher import watch
    folder=tmp_path/'input';folder.mkdir()
    p=folder/'sample.mp3'
    errors=[];done=threading.Event()
    def worker():
        engine=Organizer(Config(folder=folder,state=tmp_path/'state',stable_seconds=0))
        def emit(result):
            if any(r.get('status')=='completed' for r in result):
                done.set();raise KeyboardInterrupt()
        try: watch(engine,apply=True,interval=1,emit=emit)
        except BaseException as exc:errors.append(exc)
        finally:engine.db.close()
    thread=threading.Thread(target=worker,daemon=True);thread.start()
    time.sleep(.2);p.write_bytes(b'synthetic audio')
    assert done.wait(5)
    thread.join(3)
    assert not thread.is_alive() and not errors
    assert (folder/'Organized'/'Audio'/'sample.mp3').read_bytes()==b'synthetic audio'
