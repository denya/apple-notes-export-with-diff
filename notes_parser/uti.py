"""Uniform Type Identifier helpers."""

from __future__ import annotations


class AppleUniformTypeIdentifier:
    def __init__(self, uti: str | None) -> None:
        self.uti = uti

    def bad_uti(self) -> bool:
        return not isinstance(self.uti, str)

    def is_dynamic(self) -> bool:
        return False if self.bad_uti() else self.uti.startswith("dyn.")

    def is_public(self) -> bool:
        return False if self.bad_uti() else self.uti.startswith("public.")

    def conforms_to_audio(self) -> bool:
        if self.bad_uti():
            return False
        return self.uti in {
            "com.apple.m4a-audio",
            "com.microsoft.waveform-audio",
            "public.aiff-audio",
            "public.midi-audio",
            "public.mp3",
            "org.xiph.ogg-audio",
        }

    def conforms_to_audiovisual(self) -> bool:
        if self.bad_uti():
            return False
        return self.uti in {
            "com.apple.m4v-video",
            "com.apple.protected-mpeg-4-video",
            "com.apple.protected-mpeg-4-audio",
            "com.apple.quicktime-movie",
            "public.avi",
            "public.mpeg",
            "public.mpeg-2-video",
            "public.mpeg-2-transport-stream",
            "public.mpeg-4",
            "public.mpeg-4-audio",
        }

    def conforms_to_document(self) -> bool:
        if self.bad_uti():
            return False
        return self.uti in {
            "com.apple.iwork.numbers.sffnumbers",
            "com.apple.log",
            "com.apple.rtfd",
            "com.microsoft.word.doc",
            "com.microsoft.excel.xls",
            "com.microsoft.powerpoint.ppt",
            "com.netscape.javascript-source",
            "net.daringfireball.markdown",
            "net.openvpn.formats.ovpn",
            "org.idpf.epub-container",
            "org.oasis-open.opendocument.text",
            "org.openxmlformats.wordprocessingml.document",
        }

    def conforms_to_image(self) -> bool:
        if self.bad_uti():
            return False
        return self.uti in {
            "com.adobe.illustrator.ai-image",
            "com.adobe.photoshop-image",
            "com.adobe.raw-image",
            "com.apple.icns",
            "com.apple.macpaint-image",
            "com.apple.pict",
            "com.apple.quicktime-image",
            "com.apple.notes.sketch",
            "com.compuserve.gif",
            "com.ilm.openexr-image",
            "com.kodak.flashpix.image",
            "com.microsoft.bmp",
            "com.microsoft.ico",
            "com.sgi.sgi-image",
            "com.truevision.tga-image",
            "public.camera-raw-image",
            "public.fax",
            "public.heic",
            "public.jpeg",
            "public.jpeg-2000",
            "public.png",
            "public.svg-image",
            "public.tiff",
            "public.xbitmap-image",
            "org.webmproject.webp",
        }

    def conforms_to_inline_attachment(self) -> bool:
        return (
            False if self.bad_uti() else self.uti.startswith("com.apple.notes.inlinetextattachment")
        )

    def get_conforms_to_string(self) -> str:
        if self.bad_uti():
            return "bad_uti"
        if self.conforms_to_audio():
            return "audio"
        if self.conforms_to_document():
            return "document"
        if self.is_dynamic():
            return "dynamic"
        if self.conforms_to_image():
            return "image"
        if self.conforms_to_inline_attachment():
            return "inline"
        if self.is_public():
            return "other public"
        if self.conforms_to_audiovisual():
            return "video"
        return f"uti: {self.uti}"

    def __str__(self) -> str:
        return "" if self.uti is None else self.uti
