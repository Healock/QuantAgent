import React, { useEffect, useMemo, useState } from 'react';
import { NavLink, useLocation, useNavigate } from 'react-router-dom';
import AppBar from '@mui/material/AppBar';
import Box from '@mui/material/Box';
import Divider from '@mui/material/Divider';
import IconButton from '@mui/material/IconButton';
import List from '@mui/material/List';
import ListItemButton from '@mui/material/ListItemButton';
import ListItemIcon from '@mui/material/ListItemIcon';
import ListItemText from '@mui/material/ListItemText';
import Paper from '@mui/material/Paper';
import Toolbar from '@mui/material/Toolbar';
import useMediaQuery from '@mui/material/useMediaQuery';
import { useTheme as useMuiTheme } from '@mui/material/styles';
import Analytics from '@mui/icons-material/Analytics';
import AutoAwesome from '@mui/icons-material/AutoAwesome';
import CandlestickChart from '@mui/icons-material/CandlestickChart';
import Close from '@mui/icons-material/Close';
import Dashboard from '@mui/icons-material/Dashboard';
import DataObject from '@mui/icons-material/DataObject';
import ExpandLess from '@mui/icons-material/ExpandLess';
import ExpandMore from '@mui/icons-material/ExpandMore';
import Hub from '@mui/icons-material/Hub';
import Key from '@mui/icons-material/Key';
import Menu from '@mui/icons-material/Menu';
import Palette from '@mui/icons-material/Palette';
import Person from '@mui/icons-material/Person';
import Psychology from '@mui/icons-material/Psychology';
import Settings from '@mui/icons-material/Settings';
import SmartToy from '@mui/icons-material/SmartToy';
import Source from '@mui/icons-material/Source';
import Terminal from '@mui/icons-material/Terminal';
import { alpha } from '@mui/material/styles';
import { ThemeToggle } from './ThemeProvider';
import { LanguageSwitcher, useI18n } from '../i18n';

const drawerWidth = 276;

const primaryLinks = [
  { to: '/', labelKey: 'nav.dashboard', icon: Dashboard },
  { to: '/market', labelKey: 'nav.market', icon: CandlestickChart },
  { to: '/analysis', labelKey: 'nav.analysis', icon: Analytics },
  { to: '/conversation', labelKey: 'nav.conversation', icon: Psychology },
  { to: '/strategies', labelKey: 'nav.strategies', icon: AutoAwesome },
  { to: '/data-sources', labelKey: 'nav.dataSources', icon: DataObject },
  { to: '/plugins', labelKey: 'nav.plugins', icon: Source },
  { to: '/adapters', labelKey: 'nav.adapters', icon: Key },
  { to: '/logs', labelKey: 'nav.logs', icon: Terminal },
];

const botLinks = [
  { to: '/bots', labelKey: 'nav.botList', icon: SmartToy },
  { to: '/bots/personas', labelKey: 'nav.botPersonas', icon: Person },
];

const configLinks = [
  { to: '/config/basic', labelKey: 'nav.basicConfig', icon: Settings },
  { to: '/config/openclaw', labelKey: 'nav.openclawRuntime', icon: Hub },
  { to: '/config/models', labelKey: 'nav.modelConfig', icon: Source },
  { to: '/settings/theme', labelKey: 'nav.themeSettings', icon: Palette },
];

type ShellLinkConfig = {
  to: string;
  labelKey: string;
  icon: React.ElementType;
};

function ShellLink({ link, onNavigate }: { link: ShellLinkConfig; onNavigate: () => void }) {
  const { t } = useI18n();
  const Icon = link.icon;

  return (
    <ListItemButton
      component={NavLink}
      to={link.to}
      end={link.to === '/' || link.to === '/bots'}
      onClick={onNavigate}
      className="qa-nav-link"
      sx={{
        borderRadius: 2.2,
        minHeight: 44,
        px: 1.5,
        gap: 1,
        '&.active': {
          color: 'primary.main',
          bgcolor: theme => alpha(theme.palette.primary.main, theme.palette.mode === 'dark' ? 0.16 : 0.1),
        },
      }}
    >
      <ListItemIcon sx={{ minWidth: 34, color: 'inherit' }}>
        <Icon fontSize="small" />
      </ListItemIcon>
      <ListItemText primary={<span className="qa-nav-text">{t(link.labelKey)}</span>} />
    </ListItemButton>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const { t } = useI18n();
  const location = useLocation();
  const navigate = useNavigate();
  const muiTheme = useMuiTheme();
  const isTablet = useMediaQuery(muiTheme.breakpoints.down('lg'));
  const configActive = configLinks.some(link => link.to === location.pathname);
  const botActive = location.pathname === '/bots' || location.pathname.startsWith('/bots/');
  const [navOpen, setNavOpen] = useState(false);
  const [configOpen, setConfigOpen] = useState(configActive);
  const [botOpen, setBotOpen] = useState(botActive);

  useEffect(() => {
    if (configActive) setConfigOpen(true);
    if (botActive) setBotOpen(true);
  }, [botActive, configActive]);

  const currentTitle = useMemo(() => {
    const allLinks = [...primaryLinks, ...botLinks, ...configLinks, { to: '/profile', labelKey: 'nav.profile', icon: Person }];
    const exact = allLinks.find(link => link.to === location.pathname);
    if (exact) return t(exact.labelKey);
    if (location.pathname.startsWith('/strategies/')) return t('nav.strategies');
    return 'QuantAgent';
  }, [location.pathname, t]);

  const closeTabletNav = () => {
    setNavOpen(false);
  };

  const drawerContent = (
    <Box className="qa-sidebar-content">
      <Box className="qa-brand">
        <strong>QuantAgent</strong>
        <span>AI TRADING OS</span>
      </Box>
      <List className="qa-nav-scroll">
        {primaryLinks.slice(0, 3).map(link => <ShellLink key={link.to} link={link} onNavigate={closeTabletNav} />)}
        <ListItemButton
          className={`qa-nav-link qa-nav-group ${botActive ? 'active' : ''}`}
          onClick={() => setBotOpen(open => !open)}
          sx={{ borderRadius: 2.2 }}
        >
          <ListItemIcon sx={{ minWidth: 34, color: 'inherit' }}><SmartToy fontSize="small" /></ListItemIcon>
          <ListItemText primary={<span className="qa-nav-text">{t('nav.botManagement')}</span>} />
          {botOpen ? <ExpandLess fontSize="small" /> : <ExpandMore fontSize="small" />}
        </ListItemButton>
        {botOpen && (
          <List className="qa-nav-submenu">
            {botLinks.map(link => <ShellLink key={link.to} link={link} onNavigate={closeTabletNav} />)}
          </List>
        )}
        {primaryLinks.slice(3).map(link => <ShellLink key={link.to} link={link} onNavigate={closeTabletNav} />)}
        <ListItemButton
          className={`qa-nav-link qa-nav-group ${configActive ? 'active' : ''}`}
          onClick={() => setConfigOpen(open => !open)}
          sx={{ borderRadius: 2.2 }}
        >
          <ListItemIcon sx={{ minWidth: 34, color: 'inherit' }}><Settings fontSize="small" /></ListItemIcon>
          <ListItemText primary={<span className="qa-nav-text">{t('nav.systemConfig')}</span>} />
          {configOpen ? <ExpandLess fontSize="small" /> : <ExpandMore fontSize="small" />}
        </ListItemButton>
        {configOpen && (
          <List className="qa-nav-submenu">
            {configLinks.map(link => <ShellLink key={link.to} link={link} onNavigate={closeTabletNav} />)}
          </List>
        )}
        <ShellLink link={{ to: '/profile', labelKey: 'nav.profile', icon: Person }} onNavigate={closeTabletNav} />
      </List>
      <Divider />
      <Box className="qa-sidebar-footer">
        <LanguageSwitcher />
        <ThemeToggle />
      </Box>
    </Box>
  );

  return (
    <Box className="qa-shell">
      <AppBar
        position="fixed"
        color="transparent"
        elevation={0}
        className="qa-topbar"
        sx={{
          backdropFilter: 'blur(16px)',
          borderBottom: '1px solid',
          borderColor: 'divider',
          background: 'var(--qa-topbar-bg)',
          backgroundImage: 'none',
          color: 'var(--qa-topbar-text)',
          boxShadow: 'var(--qa-soft-shadow)',
        }}
      >
        <Toolbar>
          <IconButton
            type="button"
            color="inherit"
            aria-label={navOpen ? t('nav.closeMenu') : t('nav.openMenu')}
            onClick={() => setNavOpen(open => !open)}
            edge="start"
          >
            {navOpen && isTablet ? <Close /> : <Menu />}
          </IconButton>
          <Box className="qa-brand qa-brand--mobile">
            <strong>QuantAgent</strong>
            <span>{currentTitle}</span>
          </Box>
          <Box sx={{ flexGrow: 1 }} />
          <IconButton
            type="button"
            color="inherit"
            title={t('theme.openPalette')}
            aria-label={t('theme.openPalette')}
            onClick={() => navigate('/settings/theme')}
          >
            <Palette />
          </IconButton>
          <LanguageSwitcher className="qa-language-switcher--topbar" />
          <ThemeToggle />
        </Toolbar>
      </AppBar>

      <Paper
        component="nav"
        aria-label={t('nav.main')}
        data-open={String(navOpen)}
        className="MuiDrawer-root qa-sidebar"
        sx={{
          width: drawerWidth,
        }}
      >
        {drawerContent}
      </Paper>

      <Box component="main" className="qa-workspace">
        <Toolbar />
        {children}
      </Box>
    </Box>
  );
}
