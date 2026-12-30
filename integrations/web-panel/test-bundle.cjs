// Test-only: compile the current checkout, never an older generated snapshot.
const {buildSync}=require('esbuild')
const result=buildSync({absWorkingDir:__dirname,entryPoints:['coordination.js'],
  bundle:true,platform:'node',format:'cjs',target:'node18',
  external:['react','react-dom','react-dom/server'],write:false})
module._compile(result.outputFiles[0].text,__filename)
