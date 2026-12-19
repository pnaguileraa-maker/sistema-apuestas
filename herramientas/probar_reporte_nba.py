"""SOLO PRUEBA (rama mejora-modelo-nba): arma el PDF de hoy sin mandarlo a
Telegram, con los marcadores reales del 18-12 cargados en una copia de la
base para ver la sección de revisión."""
import os, shutil, sqlite3, sys, tempfile
sys.path.insert(0, os.getcwd())
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "x"); os.environ.setdefault("TELEGRAM_CHAT_ID", "y"); os.environ.setdefault("API_FOOTBALL_KEY", "z")
c = sqlite3.connect("apuestas.db")
res = {'Boston Celtics':(144,129),'Minnesota Timberwolves':(116,131),'Toronto Raptors':(115,112),'Milwaukee Bucks':(119,113),'Brooklyn Nets':(97,101),'San Antonio Spurs':(107,111),'Miami Heat':(117,106),'Charlotte Hornets':(121,109),'Washington Wizards':(108,105),'Memphis Grizzlies':(104,131),'New Orleans Pelicans':(112,123),'Detroit Pistons':(118,109)}
for name, (hp, ap) in res.items():
    c.execute("update nba_games set home_points=?,away_points=?,status='Game Finished' where home_team_id=(select id from nba_teams where name=?) and date between '2026-12-18T20' and '2026-12-19T06' and home_points is null", (hp, ap, name))
c.commit(); c.close()
import enviar_telegram_basquet as e
os.makedirs("salida", exist_ok=True)
e.enviar_documento_telegram = lambda ruta, caption="": shutil.copy(ruta, "salida/reporte_prueba.pdf")
e.main()
print("PDF de prueba generado")
