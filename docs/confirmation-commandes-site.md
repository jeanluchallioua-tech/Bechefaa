# Confirmation des commandes du site

Déployer le front (branche correspondante du dépôt Bechefaa-Site) avant la caisse
pour que l'adresse soit déjà demandée quand la validation serveur devient obligatoire.
Le courriel confirme uniquement un paiement complet et enregistré. Un paiement
Edenred partiel attend le règlement du complément Mollie. Aucun envoi en mode
Mollie test. Il n'y a pas de campagne ni d'envoi rétroactif.

Sur l'application Clever Cloud de la caisse, définir dans les variables
d'environnement : BECHEFAA_RECEIPT_SMTP_HOST, BECHEFAA_RECEIPT_SMTP_PORT (587 avec
STARTTLS ou 465 avec TLS), BECHEFAA_RECEIPT_SMTP_USER, BECHEFAA_RECEIPT_SMTP_PASSWORD,
BECHEFAA_RECEIPT_SMTP_FROM. Choisir une adresse autorisée par le prestataire SMTP.
Sans cette configuration la file est alimentée, mais aucun e-mail n'est envoyé.
Aucun secret ne doit être commité ou envoyé dans le chat.

Le job minute de Clever Cloud expédie la confirmation indépendamment du paiement.
La clé de commande rend la mise en file idempotente et les verrous PostgreSQL
empêchent deux processus de traiter une même ligne simultanément. Après envoi,
le message et le destinataire sont supprimés de la file ; l'identifiant conserve
la déduplication. En cas d'échec SMTP, le job réessaie jusqu'à huit fois.
Un arrêt après acceptation SMTP mais avant commit laisse un risque résiduel
de doublon ; le Message-ID est stable. L'acceptation SMTP ne garantit pas la
réception en boîte de réception.

Contrôler avec une commande autorisée vers une adresse de test. Vérifier la
réception du récapitulatif, les coordonnées en aperçu, la sortie des deux
tickets et l'absence d'interruption d'un panier. Sur la tablette, fermer puis
rouvrir la caisse après le déploiement, hors service et sans effacer les données.
