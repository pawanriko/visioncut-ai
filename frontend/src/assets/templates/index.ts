export type TemplateDef = {
  id: string
  name: string
  category: string
  description: string
  licence: string
  text: { fontFamily: string; color: string; animation: string }
  caption: { fontFamily: string; fontSize: number; color: string; highlight: string; background: string; position: 'bottom' | 'top' | 'center' }
  filter: string
  filterIntensity: number
  transition: string
  transitionDuration: number
  motion: { lowerThird: boolean; cta: string }
}

export const TEMPLATES: TemplateDef[] = [
  { id:'talking-head', name:'Talking Head', category:'Talking Head', description:'Clean captions and subtle cuts for face-to-camera videos.', licence:'Template recipe © project. Fonts: Google Fonts (SIL/OFL).', text:{fontFamily:'Inter',color:'#f5f5f5',animation:'fade'}, caption:{fontFamily:'Inter',fontSize:44,color:'#f5f5f5',highlight:'#22c55e',background:'rgba(0,0,0,0.65)',position:'bottom'}, filter:'none', filterIntensity:100, transition:'cut', transitionDuration:0.2, motion:{lowerThird:true, cta:''} },
  { id:'podcast-clip', name:'Podcast Clip', category:'Podcast', description:'Bold captions and punchy pacing for podcast moments.', licence:'Template recipe © project. Fonts: Google Fonts (SIL/OFL).', text:{fontFamily:'Montserrat',color:'#f5f5f5',animation:'pop'}, caption:{fontFamily:'Montserrat',fontSize:48,color:'#ffffff',highlight:'#22c55e',background:'rgba(0,0,0,0.75)',position:'bottom'}, filter:'warm', filterIntensity:20, transition:'fade', transitionDuration:0.3, motion:{lowerThird:true, cta:'Listen now'} },
  { id:'tutorial', name:'Tutorial / How-To', category:'Tutorial', description:'Clear step captions and minimal look for tutorials.', licence:'Template recipe © project. Fonts: Google Fonts (SIL/OFL).', text:{fontFamily:'Roboto',color:'#f5f5f5',animation:'slide-up'}, caption:{fontFamily:'Roboto',fontSize:40,color:'#f5f5f5',highlight:'#22c55e',background:'rgba(20,20,20,0.8)',position:'bottom'}, filter:'none', filterIntensity:100, transition:'dissolve', transitionDuration:0.4, motion:{lowerThird:true, cta:'Step by step'} },
  { id:'vlog', name:'Vlog', category:'Vlog', description:'Warm, lively look for vlog clips.', licence:'Template recipe © project. Fonts: Google Fonts (SIL/OFL).', text:{fontFamily:'Poppins',color:'#ffffff',animation:'fade'}, caption:{fontFamily:'Poppins',fontSize:42,color:'#ffffff',highlight:'#22c55e',background:'rgba(0,0,0,0.5)',position:'bottom'}, filter:'warm', filterIntensity:35, transition:'slide', transitionDuration:0.4, motion:{lowerThird:false, cta:''} },
  { id:'product-promo', name:'Product / Promo', category:'Promo', description:'High-contrast promo style with bold titles.', licence:'Template recipe © project. Fonts: Google Fonts (SIL/OFL).', text:{fontFamily:'Oswald',color:'#ffffff',animation:'pop'}, caption:{fontFamily:'Oswald',fontSize:46,color:'#ffffff',highlight:'#22c55e',background:'rgba(0,0,0,0.7)',position:'bottom'}, filter:'vivid', filterIntensity:30, transition:'zoom', transitionDuration:0.35, motion:{lowerThird:true, cta:'Learn more'} },
  { id:'motivational', name:'Motivational Quote', category:'Motivational', description:'Big centered text with cinematic feel.', licence:'Template recipe © project. Fonts: Google Fonts (SIL/OFL).', text:{fontFamily:'Playfair Display',color:'#f5f5f5',animation:'fade'}, caption:{fontFamily:'Playfair Display',fontSize:46,color:'#f5f5f5',highlight:'#22c55e',background:'rgba(0,0,0,0.35)',position:'center'}, filter:'cinematic', filterIntensity:40, transition:'fade', transitionDuration:0.6, motion:{lowerThird:false, cta:''} },
  { id:'news-commentary', name:'News / Commentary', category:'News', description:'Clean lower-third/news caption style.', licence:'Template recipe © project. Fonts: Google Fonts (SIL/OFL).', text:{fontFamily:'Source Sans 3',color:'#f5f5f5',animation:'slide-up'}, caption:{fontFamily:'Source Sans 3',fontSize:40,color:'#ffffff',highlight:'#22c55e',background:'rgba(0,0,0,0.85)',position:'bottom'}, filter:'cool', filterIntensity:15, transition:'cut', transitionDuration:0.1, motion:{lowerThird:true, cta:''} },
  { id:'gaming-clip', name:'Gaming Clip', category:'Gaming', description:'Punchy captions and vivid energy.', licence:'Template recipe © project. Fonts: Google Fonts (SIL/OFL).', text:{fontFamily:'Bebas Neue',color:'#ffffff',animation:'pop'}, caption:{fontFamily:'Bebas Neue',fontSize:52,color:'#ffffff',highlight:'#22c55e',background:'rgba(0,0,0,0.6)',position:'bottom'}, filter:'vivid', filterIntensity:45, transition:'zoom', transitionDuration:0.2, motion:{lowerThird:false, cta:'Follow for more'} },
  { id:'fitness-clip', name:'Fitness Clip', category:'Fitness', description:'High-energy captions and strong contrast.', licence:'Template recipe © project. Fonts: Google Fonts (SIL/OFL).', text:{fontFamily:'Oswald',color:'#ffffff',animation:'pop'}, caption:{fontFamily:'Oswald',fontSize:48,color:'#ffffff',highlight:'#22c55e',background:'rgba(0,0,0,0.6)',position:'bottom'}, filter:'contrast', filterIntensity:25, transition:'wipe', transitionDuration:0.3, motion:{lowerThird:true, cta:'Let’s go'} },
  { id:'minimal-clean', name:'Minimal Clean', category:'Minimal', description:'Simple, quiet, readable captions.', licence:'Template recipe © project. Fonts: Google Fonts (SIL/OFL).', text:{fontFamily:'Inter',color:'#f5f5f5',animation:'fade'}, caption:{fontFamily:'Inter',fontSize:38,color:'#f5f5f5',highlight:'#22c55e',background:'transparent',position:'bottom'}, filter:'none', filterIntensity:100, transition:'fade', transitionDuration:0.4, motion:{lowerThird:false, cta:''} },
]

export const TEMPLATE_CATEGORIES = ['All', ...Array.from(new Set(TEMPLATES.map(t=>t.category)))]
