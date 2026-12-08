import { BrowserRouter } from 'react-router-dom'
import { ThemeProvider, CssBaseline } from '@mui/material'
import App from './App'
import { useThemeStore } from './store/slices/uiSlice'
import { lightTheme } from './themes/lightTheme'
import { darkTheme } from './themes/darkTheme'
import { GlobalStyles } from './themes/globalStyles'

export function Root() {
  const mode = useThemeStore((s) => s.mode)
  const theme = mode === 'dark' ? darkTheme : lightTheme
  return (
    <ThemeProvider theme={theme}>
      <CssBaseline />
      <GlobalStyles />
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </ThemeProvider>
  )
}

export default Root
