"""Apply the public gallery/startup changes to the owner-private site copy."""
CHANGES = [
  [
    "  let resolveFirstGallery;\n  const firstGalleryReady = new Promise(resolve => { resolveFirstGallery = resolve; });",
    "  let resolveFirstGallery, rejectFirstGallery;\n  const firstGalleryReady = new Promise((resolve,reject) => { resolveFirstGallery = resolve; rejectFirstGallery = reject; });"
  ],
  [
    "      const playbackMode=window.PomexaTest?.mode||'direct';",
    "      await window.VachaCastPlayback?.ready();\n      const playbackMode=window.PomexaTest?.mode||'direct';"
  ],
  [
    "if(playbackMode==='hls')data=window.PomexaPlaybackView.snapshot();",
    "if(playbackMode==='hls')data=await window.PomexaPlaybackView.presentation({signal:controller.signal});"
  ],
  [
    "new Error('Artwork timeout')),4000)",
    "new Error('Artwork timeout')),wasOnline?4000:15000)"
  ],
  [
    "      if (!wasOnline) {\n        title.textContent = 'Radio Pomexa';\n        const placeholders = await Promise.all(Object.values(images).map(() => prepareArt(null)));\n        Object.values(images).forEach((image,i) => setCard(image,null,placeholders[i]));\n        stage.classList.add('live-ready'); resolveFirstGallery();\n        publishMediaMetadata(null);\n      }",
    "      if (!wasOnline) rejectFirstGallery(error);"
  ],
  [
    "      await Promise.all([firstGalleryReady,decoded(frame),...assets.map(decoded)]);",
    "      await Promise.all([firstGalleryReady,decoded(frame),...assets.map(decoded)]);\n      await Promise.all([...document.querySelectorAll('#pomexa-gallery .cover > img, #pomexa-gallery .card-reflection img')].map(decoded));"
  ]
]

def adapt(text):
    if "rejectFirstGallery(error)" in text:
        return text
    for old,new in CHANGES:
        assert text.count(old)==1, old
        text=text.replace(old,new,1)
    return text
